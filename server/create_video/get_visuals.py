"""Downloads one stock image or video (Pixabay) for every beat of a chunk.

Mostly images (small, fast) with a few videos. Searching is throttled to Pixabay's rate limit,
then every file is downloaded in parallel.
Returns {beat index: file path}. A beat that found nothing is simply missing from the result.
"""
import logging
import os
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

import requests
from PIL import Image

from config import PIXABAY_API_KEY, VIDEO_ASSET
from create_video.visual_queries import queries_for_beats

log = logging.getLogger(__name__)

PIXABAY = "https://pixabay.com/api/"
TIMEOUT = 30
DOWNLOAD_WORKERS = 8
SEARCH_INTERVAL = 0.7  # seconds between searches = ~85 per minute, under Pixabay's 100/min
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
    key = (query, kind, orientation)
    if key in _cache:
        return _cache[key]

    query = query[:100]  # Pixabay allows 100 characters
    if kind == "video":
        hits = pixabay_get(PIXABAY + "videos/", {"q": query}).get("hits", [])
    else:
        params = {"q": query, "image_type": "photo"}
        if orientation in ("horizontal", "vertical"):
            params["orientation"] = orientation
        hits = pixabay_get(PIXABAY, params).get("hits", [])
        if not hits and "orientation" in params:  # nothing in that orientation: take any, it is cropped anyway
            hits = pixabay_get(PIXABAY, {"q": query, "image_type": "photo"}).get("hits", [])

    _cache[key] = hits
    return hits


def find_media(query, kind, orientation, nth=0):
    """Returns (download_url, extension) or None.
    nth > 0 takes a later hit, so two beats with the same query don't show the same file."""
    hits = search(query, kind, orientation)
    if not hits:
        return None
    hit = hits[nth % len(hits)]

    if kind == "video":
        sizes = hit.get("videos", {})
        for name in VIDEO_SIZES:
            if sizes.get(name, {}).get("url"):
                return sizes[name]["url"], ".mp4"
        return None

    url = hit["largeImageURL"]  # up to 1280 px; use "webformatURL" (640 px) for even smaller downloads
    return url, os.path.splitext(urlparse(url).path)[1].lower() or ".jpg"


def download(url, path):
    with requests.get(url, stream=True, timeout=60) as r:
        r.raise_for_status()
        with open(path, "wb") as f:
            for block in r.iter_content(1024 * 256):
                f.write(block)


def get_visuals(beats, asset_name: str, orientation: str = "vertical") -> dict:
    """{beat i: path}. Never raises for a single bad search or download."""
    if not PIXABAY_API_KEY:
        log.warning("PIXABAY_API_KEY is not set, skipping stock visuals")
        return {}

    folder = os.path.join(VIDEO_ASSET, asset_name)
    shutil.rmtree(folder, ignore_errors=True)  # no leftovers from an earlier run
    os.makedirs(folder)
    _cache.clear()

    ideas = queries_for_beats(beats)
    for idea in ideas:
        log.info("beat %s -> %s (%s)", idea["i"], idea["query"], idea["type"])

    # phase 1: find a url for every beat (one by one, throttled)
    plan, alias, by_url, used = [], {}, {}, {}
    for idea in ideas:
        key = (idea["query"], idea["type"])
        nth = used.get(key, 0)
        used[key] = nth + 1
        try:
            found = find_media(idea["query"], idea["type"], orientation, nth)
            if not found and idea["type"] == "video":
                found = find_media(idea["query"], "image", orientation, nth)
        except requests.RequestException as e:
            log.warning("search %r failed: %s", idea["query"], e)
            continue
        if not found:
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