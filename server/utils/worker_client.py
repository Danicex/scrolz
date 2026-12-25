"""Talks to the video worker (the vid-pipeline Docker container on Vast.ai).

    submit_job(...)   POST /jobs            the worker answers 202 and starts; it calls us back when it is done
    job_progress(...) GET  /jobs/{job_id}   live progress, only used to make the status endpoint nicer
"""
import json
import logging
from typing import Optional

import requests

import config

log = logging.getLogger(__name__)

ACTIONS = ("summary", "quiz", "tts", "video", "podcast")  # what the worker can do per chunk
DEFAULT_ACTIONS = {"summary": True, "quiz": True, "tts": True, "video": True, "podcast": False}

# the app's setting names -> the worker's names (voices already match: voice_1 .. voice_5)
TEMPLATES = {"video_tmplt_1": "vt_a", "video_tmplt_2": "vt_b", "video_tmplt_3": "vt_c"}


class WorkerError(RuntimeError):
    pass


def parse_actions(raw) -> dict:
    """What the app asked for -> {"summary": bool, ...}. raw: JSON text, a dict, or None (= the defaults).
    Raises ValueError for an unknown action or when nothing is switched on."""
    if raw in (None, ""):
        return dict(DEFAULT_ACTIONS)
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError as e:
            raise ValueError(f"actions must be a JSON object like {json.dumps(DEFAULT_ACTIONS)}") from e
    if not isinstance(raw, dict):
        raise ValueError("actions must be a JSON object")
    unknown = sorted(set(raw) - set(ACTIONS))
    if unknown:
        raise ValueError(f"unknown action(s) {unknown}; allowed: {list(ACTIONS)}")
    actions = {name: bool(raw.get(name, False)) for name in ACTIONS}
    if not any(actions.values()):
        raise ValueError("switch on at least one action")
    return actions


def options_for(settings) -> dict:
    """The user's saved voice / template (a UserSettings row, or None) -> the worker's options."""
    if settings is None:
        return {}
    voice = getattr(settings.voice, "value", settings.voice)
    template = getattr(settings.video_template, "value", settings.video_template)
    return {"voice": voice, "video_tmpl": TEMPLATES.get(template, "vt_a")}


def _headers():
    return {"X-Worker-Token": config.WORKER_TOKEN}


def missing_settings() -> list:
    return [name for name, value in (
        ("VIDEO_WORKER_URL", config.VIDEO_WORKER_URL),
        ("WORKER_TOKEN", config.WORKER_TOKEN),
        ("CALLBACK_BASE_URL (or BASE_URL)", config.CALLBACK_BASE_URL),
    ) if not value]


def callback_url(job_id: str) -> str:
    return f"{config.CALLBACK_BASE_URL}/worker/jobs/{job_id}/done"


def submit_job(job_id: str, project_id: int, chunks: dict, actions: dict, options: Optional[dict] = None) -> dict:
    """Send the chunks (text only) and the actions to the worker. Returns the worker's answer.
    The worker answers 202 at once, so this never waits for the video."""
    missing = missing_settings()
    if missing:
        raise WorkerError(f"the video worker is not configured, set in .env: {', '.join(missing)}")

    body = {
        "job_id": job_id,
        "project_id": project_id,
        "chunks": {key: {"text": text, "video_url": None, "audio_url": None, "quiz": None,
                         "summary": None, "podcast_url": None} for key, text in chunks.items()},
        "actions": actions,
        "options": options or {},
        "callback_url": callback_url(job_id),
    }
    try:
        res = requests.post(f"{config.VIDEO_WORKER_URL}/jobs", json=body, headers=_headers(),
                            timeout=config.WORKER_SUBMIT_TIMEOUT)
    except requests.RequestException as e:
        raise WorkerError(f"could not reach the video worker: {e}") from e
    if res.status_code not in (200, 202):  # 200 = the worker already had this job_id (a retry)
        raise WorkerError(f"the video worker refused the job ({res.status_code}): {res.text[:300]}")
    return res.json()


def job_progress(job_id: str) -> Optional[dict]:
    """{"status", "progress": {"stage", "done", "total"}, ...} or None when the worker can't be asked right now."""
    if not (config.VIDEO_WORKER_URL and config.WORKER_TOKEN):
        return None
    try:
        res = requests.get(f"{config.VIDEO_WORKER_URL}/jobs/{job_id}", headers=_headers(), timeout=3)
        return res.json() if res.status_code == 200 else None
    except (requests.RequestException, ValueError):
        return None
