"""The worker API. The backend sends the chunks json + an actions object; this file runs the features it asks for.

    POST   /jobs                 start a job (answers 202 at once, the work runs in the background)
    GET    /jobs/{job_id}        status + progress + errors
    GET    /jobs/{job_id}/result the finished json (only needed if the callback never arrived)
    DELETE /jobs/{job_id}        "I have saved it": forgets the job and deletes its json
    GET    /health               no token needed

One job:  actions -> work list -> features run -> files go to R2 (migrate.py) -> json with links is POSTed back
to callback_url -> temporary files are deleted.
Run:  uvicorn main:app --host 0.0.0.0 --port 8000
"""
import copy
import hmac
import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Optional

import requests
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator

import config
import create_podcast
import create_quiz
import create_video
import generate_summary
import migrate
import tts
from utils import CHUNK_FIELDS, ChunkContext, is_empty, is_remote, load_json, safe_name, save_json

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("worker")

# action name -> (module with run(ctx), the chunk field its result is stored in).
# The order here is the order they run in: video comes last because it needs the audio from tts.
ACTIONS = {
    "summary": (generate_summary, "summary"),
    "quiz": (create_quiz, "quiz"),
    "tts": (tts, "audio_url"),
    "podcast": (create_podcast, "podcast_url"),
    "video": (create_video, "video_url"),
}
PARALLEL_ACTIONS = ("summary", "quiz", "tts", "podcast")  # independent API calls: run side by side
LOCAL_FILE_FIELDS = ("video_url", "audio_url", "podcast_url")

app = FastAPI(title="vid-pipeline worker")
executor = ThreadPoolExecutor(config.MAX_CONCURRENT_JOBS)  # jobs beyond this wait in line
JOBS: dict = {}
LOCK = threading.RLock()  # re-entrant: public() is called both with and without it held


# ================================================================== API
def require_token(x_worker_token: str = Header(default="")):
    if not config.WORKER_TOKEN:  # fail closed: a GPU box on the public internet must never run open
        raise HTTPException(503, "WORKER_TOKEN is not set on this worker")
    if not hmac.compare_digest(x_worker_token.encode(), config.WORKER_TOKEN.encode()):
        raise HTTPException(401, "bad X-Worker-Token")


class JobRequest(BaseModel):
    job_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,100}$")
    project_id: int
    chunks: dict[str, dict]  # {"chunk_1": {"text": "...", "video_url": null, ...}}
    actions: dict[str, bool]  # {"tts": true, "video": true, "podcast": false, ...}
    options: dict = Field(default_factory=dict)  # optional: {"voice": "voice_1", "video_tmpl": "vt_a"}
    callback_url: Optional[str] = None

    @field_validator("actions")
    @classmethod
    def known_actions(cls, v):
        unknown = sorted(set(v) - set(ACTIONS))
        if unknown:
            raise ValueError(f"unknown action(s) {unknown}; allowed: {list(ACTIONS)}")
        return v

    @field_validator("chunks")
    @classmethod
    def chunks_have_text(cls, v):
        if not v:
            raise ValueError("chunks is empty")
        bad = [k for k, c in v.items() if not isinstance(c.get("text"), str) or not c["text"].strip()]
        if bad:
            raise ValueError(f"these chunks have no text: {bad}")
        return v


@app.get("/health")
def health():
    with LOCK:
        active = sum(1 for j in JOBS.values() if j["status"] in ("queued", "running"))
    return {"status": "ok", "active_jobs": active}


@app.post("/jobs", status_code=202, dependencies=[Depends(require_token)])
def create_job(req: JobRequest):
    with LOCK:
        if req.job_id in JOBS:  # the backend retried the request: do not run it twice
            return JSONResponse(public(JOBS[req.job_id]), status_code=200)

    chunks = normalize(req.chunks)
    work = plan_work(req.actions, chunks)
    missing = missing_env(work) + migrate.missing_settings()
    if missing:  # better to refuse now than to run on a GPU for nothing
        raise HTTPException(503, {"error": "worker is not configured", "missing_env": sorted(set(missing))})

    job = {
        "job_id": req.job_id,
        "status": "queued",
        "progress": {"stage": "queued", "done": 0, "total": sum(len(v) for v in work.values())},
        "errors": {},
        "delivered": False,
        "created_at": time.time(),
        "_request": req,
        "_chunks": chunks,
        "_work": work,
    }
    with LOCK:
        JOBS[req.job_id] = job
    executor.submit(run_job, req.job_id)
    return public(job)


@app.get("/jobs/{job_id}", dependencies=[Depends(require_token)])
def job_status(job_id: str):
    return public(get_job(job_id))


@app.get("/jobs/{job_id}/result", dependencies=[Depends(require_token)])
def job_result(job_id: str):
    path = result_path(job_id)
    if not os.path.isfile(path):
        raise HTTPException(404, "no result yet (or it was already deleted)")
    return load_json(path)


@app.delete("/jobs/{job_id}", dependencies=[Depends(require_token)])
def forget_job(job_id: str):
    job = get_job(job_id)
    if job["status"] in ("queued", "running"):
        raise HTTPException(409, "job is still running")
    with LOCK:
        JOBS.pop(job_id, None)
    remove_quietly(result_path(job_id))
    migrate.cleanup_job(job_id)
    return {"deleted": job_id}


def get_job(job_id: str) -> dict:
    with LOCK:
        job = JOBS.get(job_id)
    if not job:
        raise HTTPException(404, "unknown job (the worker may have restarted: send it again)")
    return job


def public(job: dict) -> dict:
    """The job without its private (underscore) parts, as a deep copy taken under the lock, so a status
    poll never sees half of an update (for example stage "finished" next to delivered false)."""
    with LOCK:
        return copy.deepcopy({k: v for k, v in job.items() if not k.startswith("_")})


def set_state(job: dict, stage: Optional[str] = None, **fields):
    """Changes the job's stage and/or fields in one step that status polls cannot see half-done."""
    with LOCK:
        if stage:
            job["progress"]["stage"] = stage
        job.update(fields)


def add_errors(job: dict, errors: dict):
    with LOCK:
        job["errors"].update(errors)


# ================================================================== planning
def normalize(chunks: dict) -> dict:
    """Every chunk gets every contract key (null when missing). Extra keys the backend sent are kept."""
    out = {}
    for key, chunk in chunks.items():
        item = dict(chunk)
        for field in CHUNK_FIELDS:
            item.setdefault(field, None)
        out[key] = item
    return out


def plan_work(actions: dict, chunks: dict) -> dict:
    """{"summary": ["chunk_1", ...], "tts": [...], ...}: which chunks each action must run for, in running order.

    - an action only runs for chunks that do not have its result yet (a re-sent job costs nothing extra)
    - video needs audio: when a chunk needs a video and has no audio, tts runs for it too
    """
    wanted = {a for a, on in actions.items() if on}
    work = {}
    for action, (_module, field) in ACTIONS.items():
        keys = []
        for key, chunk in chunks.items():
            needed = action in wanted and is_empty(chunk.get(field))
            if action == "tts" and "video" in wanted and is_empty(chunk.get("video_url")) and is_empty(chunk.get("audio_url")):
                needed = True
            if needed:
                keys.append(key)
        if keys:
            work[action] = keys
    return work


def missing_env(work: dict) -> list:
    """Settings the planned work needs but the worker does not have."""
    missing = []
    if any(a in work for a in ("summary", "quiz", "podcast")) and not os.getenv("OPENAI_API_KEY"):
        missing.append("OPENAI_API_KEY")
    if "podcast" in work and not config.ELEVENLABS_API_KEY:
        missing.append("ELEVENLABS_API_KEY")
    if "podcast" in work:
        missing += [name for name, env in (("ALISHA_VOICE_ID", "alisha"), ("STEVE_VOICE_ID", "steve"))
                    if not config.PODCAST_VOICES[env]]
    return missing


# ================================================================== running a job
def run_one(job: dict, action: str, key: str, shared: dict):
    """One feature on one chunk. A failure is recorded and the rest of the job carries on."""
    module, field = ACTIONS[action]
    req, chunks = job["_request"], job["_chunks"]
    try:
        chunks[key][field] = module.run(ChunkContext(req.job_id, key, chunks[key], req.options, shared))
    except Exception as e:  # noqa: BLE001
        log.exception("[%s] %s failed for %s", req.job_id, action, key)
        add_errors(job, {f"{key}.{action}": f"{type(e).__name__}: {e}"})
    finally:
        with LOCK:
            job["progress"]["done"] += 1


def run_job(job_id: str):
    job = JOBS[job_id]
    req, chunks, work = job["_request"], job["_chunks"], job["_work"]
    failed_actions = 0
    try:
        set_state(job, status="running")
        shared = {"texts": [c["text"] for c in chunks.values()]}  # job-wide scratch space for the modules (the theme reads all texts)

        # 1) independent features, all chunks side by side
        set_state(job, stage="generating")
        tasks = [(a, k) for a in PARALLEL_ACTIONS for k in work.get(a, [])]
        with ThreadPoolExecutor(config.IO_WORKERS) as pool:
            list(pool.map(lambda t: run_one(job, t[0], t[1], shared), tasks))

        # 2) videos: one chunk at a time (ffmpeg and whisper already use all the cores / the GPU)
        set_state(job, stage="video")
        for key in work.get("video", []):
            run_one(job, "video", key, shared)

        failed_actions = len(job["errors"])

        # 3) temporary files -> R2, paths become r2:// links
        set_state(job, stage="migrating")
        migrate_errors = migrate.migrate_chunks(req.project_id, chunks)
        add_errors(job, migrate_errors)

        total = job["progress"]["total"]
        if not job["errors"]:
            set_state(job, status="done")
        elif failed_actions < total:
            set_state(job, status="partial")
        else:
            set_state(job, status="failed")

        if not migrate_errors:  # keep the files if an upload failed, so it can be looked at
            migrate.cleanup_job(job_id)
    except Exception as e:  # noqa: BLE001 - the backend must always hear how the job ended
        log.exception("[%s] job crashed", job_id)
        add_errors(job, {"job": f"{type(e).__name__}: {e}"})
        set_state(job, status="failed")
        migrate.cleanup_job(job_id)

    set_state(job, stage="delivering")
    payload = build_payload(job)
    save_json(result_path(job_id), payload)
    delivered = deliver(req.callback_url, payload)
    if delivered:
        remove_quietly(result_path(job_id))  # the backend has it
    set_state(job, stage="finished", delivered=delivered)  # stage and delivered change together
    log.info("[%s] %s (%s)", job_id, job["status"], "delivered" if delivered else "not delivered")


def build_payload(job: dict) -> dict:
    """What the backend writes to its database."""
    chunks = {}
    for key, chunk in job["_chunks"].items():
        item = dict(chunk)
        for field in LOCAL_FILE_FIELDS:  # a local path must never reach the database
            if item.get(field) and not is_remote(item[field]):
                item[field] = None
        chunks[key] = item
    return {
        "job_id": job["job_id"],
        "project_id": job["_request"].project_id,
        "status": job["status"],
        "chunks": chunks,
        "errors": dict(job["errors"]),
    }


def deliver(callback_url: Optional[str], payload: dict) -> bool:
    """POST the payload to the backend. Retries with a growing wait. False = the backend can still GET .../result."""
    if not callback_url:
        return False
    for attempt in range(config.CALLBACK_RETRIES):
        try:
            res = requests.post(callback_url, json=payload, headers={"X-Worker-Token": config.WORKER_TOKEN}, timeout=60)
            res.raise_for_status()
            return True
        except requests.RequestException as e:
            log.warning("callback attempt %d failed: %s", attempt + 1, e)
            time.sleep(min(2 ** (attempt + 1), 60))
    return False


def result_path(job_id: str) -> str:
    return os.path.join(config.JSON_DIR, f"{safe_name(job_id)}.json")


def remove_quietly(path: str):
    try:
        os.remove(path)
    except FileNotFoundError:
        pass


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=int(os.getenv("PORT", "8000")))
