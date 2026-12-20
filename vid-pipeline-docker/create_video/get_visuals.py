"""Downloads one stock picture or video (Pixabay) for every beat of a chunk.

The search for each beat comes from visual_queries.py (theme and context aware) and says which kind of
picture to look for: photo, illustration, vector (flat icons and diagrams) or video. Pixabay returns several
candidates per search; instead of taking the first one we rank them by their TAGS (matches the search and the
subject's keywords, never one tagged with a word the theme says to avoid). When a search finds nothing the
beat walks a fallback ladder (see attempts()), so it never ends up off-subject if it can be helped.

Searching is throttled to Pixabay's rate limit, then every file is downloaded in parallel.
Returns {beat index: file path}. A beat that found nothing is simply missing from the result.
"""
import logging
import os
import re
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

import requests
from PIL import Image

from config import ASSETS_DIR, PIXABAY_API_KEY
from create_video.theme import DEFAULT_THEME, clean_theme
from create_video.visual_queries import queries_for_beats

log = logging.getLogger(__name__)

PIXABAY = "https://pixabay.com/api/"
TIMEOUT = 30
DOWNLOAD_WORKERS = 8
SEARCH_INTERVAL = 0.7  # seconds between searches = ~85 per minute, under Pixabay's 100/min
PER_PAGE = 12  # candidates per search: more to choose from, still one request
IMAGE_KINDS = ("photo", "illustration", "vector")
TOP_CHOICES = 3  # beats with the same search take different ones of the best few, not the same picture twice
VIDEO_SIZES = ("small", "medium", "tiny", "large")  # smaller file = faster download
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".webp")

_last_search = 0.0
_cache = {}  # (query, kind, orientation) -> hits, so a repeated query costs no request


def pixabay_get(url, params):
    """GET with the API key, spaced out. Waits and retries once if the rate limit is hit."""
    global _last_search
    params = {"key": PIXABAY_API_KEY, "per_page": 5, "safesearch": "true", **params}  # per_page minimum is 3
    for attempt in range(2):
        wait = SEARCH_INTERVAL - (time.time() - _last_search)
        if wait > 0:
            time.sleep(wait)
        _last_search = time.time()

        r = requests.get(url, params=params, timeout=TIMEOUT)
        if r.status_code == 429 and attempt == 0:
            time.sleep(min(int(r.headers.get("X-RateLimit-Reset", 30)), 60))
            continue
        r.raise_for_status()
        return r.json()


def search(query, kind, orientation):
    """Raw Pixabay hits for one search. kind: photo | illustration | vector | video."""
    key = (query, kind, orientation)
    if key in _cache:
        return _cache[key]

    query = query[:100]  # Pixabay allows 100 characters
    if kind == "video":
        hits = pixabay_get(PIXABAY + "videos/", {"q": query, "per_page": PER_PAGE}).get("hits", [])
    else:
        params = {"q": query, "image_type": kind, "per_page": PER_PAGE}
        if orientation in ("horizontal", "vertical"):
            params["orientation"] = orientation
        hits = pixabay_get(PIXABAY, params).get("hits", [])
        if not hits and "orientation" in params:  # nothing in that orientation: take any, it is cropped anyway
            hits = pixabay_get(PIXABAY, {"q": query, "image_type": kind, "per_page": PER_PAGE}).get("hits", [])

    _cache[key] = hits
    return hits


def _stem(word):
    """locks -> lock, so "padlock" and "padlocks" match."""
    return word[:-1] if len(word) > 3 and word.endswith("s") else word


def _tags(hit):
    """A hit's tags as a set of stems: "cyber security, Locks" -> {"cyber", "security", "lock"}."""
    return {_stem(t) for t in re.findall(r"[a-z]+", str(hit.get("tags", "")).lower())}


def rank(hits, query, theme):
    """The usable hits, best first. A hit tagged with one of the theme's avoid words is dropped (a security
    guard in a cybersecurity video). Score = 3 per search word in the tags + 1 per subject keyword; ties keep
    Pixabay's own order."""
    avoid = {_stem(w) for w in theme["avoid"]}
    want = {_stem(w) for w in query.split()}
    topic = {_stem(w) for w in theme["keywords"]}

    scored = []
    for position, hit in enumerate(hits):
        tags = _tags(hit)
        if tags & avoid:
            continue
        scored.append((-(3 * len(want & tags) + len(topic & tags)), position, hit))
    return [hit for _, _, hit in sorted(scored, key=lambda item: item[:2])]


def find_media(query, kind, orientation, nth=0, theme=None):
    """Returns (download_url, extension, tags) or None.
    nth > 0 takes another of the best few, so two beats with the same search don't show the same file."""
    hits = rank(search(query, kind, orientation), query, theme or DEFAULT_THEME)
    if not hits:
        return None
    hit = hits[nth % min(len(hits), TOP_CHOICES)]
    tags = str(hit.get("tags", ""))

    if kind == "video":
        sizes = hit.get("videos", {})
        for name in VIDEO_SIZES:
            if sizes.get(name, {}).get("url"):
                return sizes[name]["url"], ".mp4", tags
        return None

    url = hit["largeImageURL"]  # up to 1280 px; use "webformatURL" (640 px) for even smaller downloads
    return url, os.path.splitext(urlparse(url).path)[1].lower() or ".jpg", tags


def attempts(idea, theme):
    """The searches to try for one beat, best first (at most 4, so a beat that finds nothing stays cheap):
      1. what the LLM asked for
      2. the same words as the theme's picture style (a video, or another type, that found nothing)
      3. only the last word of the search ("cyber security" -> "security"; the avoid filter keeps it on subject)
      4. the theme's own fallback search, always on subject
    """
    query, kind = idea["query"], idea["type"]
    style = theme["style"] if theme["style"] in IMAGE_KINDS else "photo"
    image_kind = kind if kind in IMAGE_KINDS else style

    steps = [(query, kind), (query, style), (query.split()[-1], image_kind), (theme["fallback"], style)]
    return list(dict.fromkeys(steps))


def find_for_idea(idea, orientation, theme, used):
    """(url, extension) for one beat, walking the fallback ladder. None if nothing was found.
    Raises requests.RequestException when Pixabay itself fails (the caller skips the beat)."""
    for step, (query, kind) in enumerate(attempts(idea, theme)):
        nth = used.get((query, kind), 0)
        found = find_media(query, kind, orientation, nth, theme)
        if found:
            used[(query, kind)] = nth + 1
            url, ext, tags = found
            log.info("beat %s -> %r (%s)%s  tags: %s", idea["i"], query, kind,
                     "" if step == 0 else f"  [fallback step {step + 1}]", tags)
            return url, ext
    return None


def download(url, path):
    with requests.get(url, stream=True, timeout=60) as r:
        r.raise_for_status()
        with open(path, "wb") as f:
            for block in r.iter_content(1024 * 256):
                f.write(block)


def get_visuals(beats, asset_name: str, orientation: str = "vertical", theme=None, context: str = "") -> dict:
    """{beat i: path}. Never raises for a single bad search or download.
    theme: the job's theme (create_video/theme.py); context: the whole text of the chunk."""
    if not PIXABAY_API_KEY:
        log.warning("PIXABAY_API_KEY is not set, skipping stock visuals")
        return {}

    folder = os.path.join(ASSETS_DIR, asset_name)
    shutil.rmtree(folder, ignore_errors=True)  # no leftovers from an earlier run
    os.makedirs(folder)
    _cache.clear()

    theme = clean_theme(theme) if theme else dict(DEFAULT_THEME)
    ideas = queries_for_beats(beats, theme, context)
    for idea in ideas:
        log.info("beat %s: asked for %r (%s)", idea["i"], idea["query"], idea["type"])

    # phase 1: find a url for every beat (one by one, throttled)
    plan, alias, by_url, used = [], {}, {}, {}
    for idea in ideas:
        try:
            found = find_for_idea(idea, orientation, theme, used)
        except requests.RequestException as e:
            log.warning("search %r failed: %s", idea["query"], e)
            continue
        if not found:
            log.info("beat %s: nothing found for %r", idea["i"], idea["query"])
            continue

        url, ext = found
        if url in by_url:  # same file already planned: reuse it, no second download
            alias[idea["i"]] = by_url[url]
            continue
        path = os.path.join(folder, f"beat_{idea['i']}{ext}")
        by_url[url] = path
        plan.append((idea["i"], url, path))

    # phase 2: download everything in parallel
    def fetch(item):
        i, url, path = item
        try:
            download(url, path)
            if path.lower().endswith(IMAGE_EXT):
                with Image.open(path) as im:
                    im.verify()  # a broken picture would crash ffmpeg for the whole chunk
            return i, path
        except Exception as e:
            log.warning("download %s failed: %s", url, e)
            if os.path.exists(path):
                os.remove(path)
            return i, None

    with ThreadPoolExecutor(DOWNLOAD_WORKERS) as ex:
        saved = {i: p for i, p in ex.map(fetch, plan) if p}

    for i, path in alias.items():
        if path in saved.values():
            saved[i] = path
    return saved