"""Small helpers shared by every module: the chunk context, LLM calls, downloads, audio joining."""
import json
import logging
import os
import re
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

import requests

import config

log = logging.getLogger(__name__)

# the keys every chunk has in the job json (any of them can be null)
CHUNK_FIELDS = ("text", "video_url", "audio_url", "quiz", "summary", "podcast_url")


# ---------------------------------------------------------------- chunk context
@dataclass
class ChunkContext:
    """What a feature module gets. Every module is `run(ctx) -> value`; main.py stores the value in the chunk."""

    job_id: str
    key: str  # "chunk_1"
    chunk: dict  # the chunk as it is right now (text, audio_url, ...)
    options: dict = field(default_factory=dict)  # e.g. {"voice": "voice_1", "video_tmpl": "vt_a"}
    shared: dict = field(default_factory=dict)  # job-wide scratch space (e.g. the background music playlist)

    @property
    def text(self) -> str:
        return (self.chunk.get("text") or "").strip()

    def out_path(self, folder: str, suffix: str) -> str:
        """<folder>/<job_id>/<chunk key><suffix>, the folder is created."""
        directory = os.path.join(folder, safe_name(self.job_id))
        os.makedirs(directory, exist_ok=True)
        return os.path.join(directory, f"{safe_name(self.key)}{suffix}")


def safe_name(value) -> str:
    return re.sub(r"[^\w.-]+", "_", str(value)).strip("._") or "x"


def is_remote(path) -> bool:
    return bool(path) and str(path).startswith(("http://", "https://", "r2://"))


def is_empty(value) -> bool:
    return value is None or value == "" or value == []


# ---------------------------------------------------------------- json
def save_json(path: str, data: Any) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)  # a crash never leaves a half-written file


def load_json(path: str) -> Any:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


# ---------------------------------------------------------------- LLM
@lru_cache(maxsize=1)
def _openai():
    import openai  # imported here so the file can be imported without the key

    return openai.OpenAI()  # reads OPENAI_API_KEY


def ask_llm(prompt: str, max_tokens: int = 1500) -> str:
    reply = _openai().chat.completions.create(
        model=config.LLM_MODEL,
        max_completion_tokens=max_tokens,
        messages=[{"role": "user", "content": prompt}],
    )
    return reply.choices[0].message.content or ""


def ask_llm_json(prompt: str, retries: int = 1, max_tokens: int = 1500):
    """Ask for JSON and parse it. Retries once, returns None if it still isn't valid."""
    for _ in range(retries + 1):
        raw = re.sub(r"^```(?:json)?|```$", "", ask_llm(prompt, max_tokens).strip(), flags=re.MULTILINE).strip()
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            # a JSON array or object hiding in extra text: cut from the first [ or { to the last ] or }
            starts = [i for i in (raw.find("["), raw.find("{")) if i != -1]
            if starts:
                first = min(starts)
                last = raw.rfind("]" if raw[first] == "[" else "}")
                try:
                    return json.loads(raw[first:last + 1])
                except json.JSONDecodeError:
                    pass
    log.warning("LLM did not return valid JSON")
    return None


# ---------------------------------------------------------------- http
def post_with_retry(url, tries=4, **kwargs):
    """POST that waits and retries on 429 / 5xx / network errors (ElevenLabs answers 429 when too many requests run at once)."""
    last = None
    for attempt in range(tries):
        try:
            res = requests.post(url, **kwargs)
            if res.status_code not in (429, 500, 502, 503, 504):
                res.raise_for_status()
                return res
            last = requests.HTTPError(f"{res.status_code} from {url}: {res.text[:300]}", response=res)
        except (requests.ConnectionError, requests.Timeout) as e:
            last = e
        if attempt < tries - 1:
            time.sleep(2 ** attempt * 2)  # 2s, 4s, 8s
    raise last


# ---------------------------------------------------------------- text
def split_text(text: str, max_chars: int):
    """Sentences grouped into pieces of at most max_chars (a single longer sentence is cut at the limit)."""
    pieces, current = [], ""
    for sentence in re.split(r"(?<=[.!?])\s+", text.strip()):
        while len(sentence) > max_chars:  # one giant "sentence" (no punctuation)
            if current:
                pieces.append(current)
                current = ""
            pieces.append(sentence[:max_chars])
            sentence = sentence[max_chars:]
        if current and len(current) + len(sentence) + 1 > max_chars:
            pieces.append(current)
            current = sentence
        else:
            current = f"{current} {sentence}".strip()
    if current:
        pieces.append(current)
    return pieces


# ---------------------------------------------------------------- audio
def concat_audio(parts, out_path: str) -> str:
    """Join mp3 files (same format) into one without re-encoding. One part: just move it."""
    if len(parts) == 1:
        os.replace(parts[0], out_path)
        return out_path

    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as f:
        for p in parts:
            f.write("file '" + os.path.abspath(p).replace("'", "'\\''") + "'\n")
        list_path = f.name
    try:
        done = subprocess.run(
            ["ffmpeg", "-y", "-hide_banner", "-nostdin", "-v", "error",
             "-f", "concat", "-safe", "0", "-i", list_path, "-c", "copy", out_path],
            capture_output=True, text=True,
        )
        if done.returncode != 0:
            raise RuntimeError(f"ffmpeg could not join the audio parts: {done.stderr[-500:]}")
    finally:
        os.remove(list_path)
        for p in parts:
            if os.path.exists(p):
                os.remove(p)
    return out_path


def download(url: str, dest: str) -> str:
    """http(s) or r2:// -> a local file."""
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    if url.startswith("r2://"):
        import migrate  # imported here: migrate imports this file

        migrate.download_ref(url, dest)
        return dest
    with requests.get(url, stream=True, timeout=60) as r:
        r.raise_for_status()
        with open(dest, "wb") as f:
            for block in r.iter_content(1024 * 256):
                f.write(block)
    return dest
