"""Job status kept in Redis, so you can see what a job is doing and where it broke.

One record per upload, key  task:<task_id>
{
  "status":   "pending" | "processing_pdf" | "tts" | "quiz" | ... | "migrating" | "done" | "partial" | "failed",
  "percent":  0-100,
  "modules":  {"tts": "done", "video": "running", "quiz": "failed", ...},   <- one state per module
               waiting -> queued -> running -> done | failed | skipped
  "module_errors": {"quiz": "ValueError: ..."},                             <- why a module failed / was skipped
  "plan":     {"requested", "auto_enabled", "run", "weights"},
  "current":  {"stage", "step", "chunk", "total_chunks", "msg"},            <- what it is doing right now
  "events":   [ ... every step so far, with time ... ],                      <- history
  "error", "failed_at", "traceback"                                          <- only when the whole job failed
}

"done"    = every module worked.   "partial" = some modules failed, the rest are saved and usable.
"failed"  = the job could not continue (the pdf could not be read, or every module failed).

Modules run in separate Celery tasks, maybe on separate workers, so every change to the record
is made under a Redis lock (read -> change -> write must not interleave).
"""
import json
import logging
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Callable, Optional

from redis_client import redis_client

log = logging.getLogger(__name__)

TTL = 60 * 60 * 24  # 24h
MAX_EVENTS = 300

# records made without a plan (seed_redis.py, old jobs): stage 1 is the first 40%, the video the rest
STAGE_RANGE = {"processing_pdf": (0, 40), "creating_video": (40, 100)}

# progress stage name -> the name used in the plan weights
STAGE_TO_MODULE = {"processing_pdf": "ingest", "creating_video": "video", "migrating": "storage"}

TERMINAL_MODULE_STATES = ("done", "failed", "skipped")
FINAL_STATUSES = ("done", "partial", "failed")


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _key(task_id):
    return f"task:{task_id}"


@contextmanager
def _locked(task_id):
    with redis_client.lock(f"lock:task:{task_id}", timeout=10, blocking_timeout=5):
        yield


def mutate_task(task_id: str, change: Callable[[dict], None]) -> dict:
    """Read the record, let `change` edit it, write it back; nobody else can edit it in between."""
    with _locked(task_id):
        raw = redis_client.get(_key(task_id))
        data = json.loads(raw) if raw else {}
        change(data)
        redis_client.set(_key(task_id), json.dumps(data), ex=TTL)
        return data


def init_task(task_id: str, task_type: str, project_name: str, plan: Optional[dict] = None, **fields):
    """Called by the API before the job is queued. `plan` = Plan.to_dict() (see modules/registry.py)."""
    payload = {
        "task_type": task_type,
        "status": "pending",
        "percent": 0,
        "start_time": _now(),
        "json_path": "",
        "project_id": None,
        "project_name": project_name,
        "current": {"stage": "pending", "step": "queued", "chunk": None, "total_chunks": None, "msg": ""},
        "events": [],
        **fields,
    }
    if plan:
        payload["plan"] = plan
        payload["weights"] = plan["weights"]
        payload["modules"] = {m: "waiting" for m in plan["run"]}
        payload["module_errors"] = {}
        payload["module_progress"] = {}
    redis_client.set(_key(task_id), json.dumps(payload), ex=TTL)


def update_task(task_id: str, **fields):
    """Merge fields into an existing task record."""
    mutate_task(task_id, lambda d: d.update(fields))


def get_task(task_id: str) -> Optional[dict]:
    raw = redis_client.get(_key(task_id))
    return json.loads(raw) if raw else None


def _percent(data: dict, stage: str, fraction: float) -> float:
    weights = data.get("weights")
    if not weights:  # record without a plan
        lo, hi = STAGE_RANGE.get(stage, (0, 100))
        return round(lo + (hi - lo) * fraction, 1)
    progress = data.get("module_progress", {})
    total = sum(weights.values())
    done = sum(w * progress.get(name, 0.0) for name, w in weights.items())
    return round(100 * done / total, 1)


def log_step(task_id, stage, step, chunk=None, total=None, msg="", fraction=0.0, record=True):
    """Say what the job is doing now.
    fraction = how far through this stage (0 to 1). record=False updates the numbers
    without adding a line to the history (used for the frame counter while rendering)."""
    fraction = max(0.0, min(1.0, fraction))
    module = STAGE_TO_MODULE.get(stage, stage)
    current = {"stage": stage, "step": step, "chunk": chunk, "total_chunks": total, "msg": msg}
    percent = 0.0

    def change(data):
        nonlocal percent
        data.setdefault("module_progress", {})[module] = fraction
        percent = _percent(data, stage, fraction)
        events = data.get("events", [])
        if record:
            events.append({"at": _now(), "percent": percent, **current})
        data["percent"] = percent
        data["current"] = current
        data["events"] = events[-MAX_EVENTS:]
        if data.get("status") not in FINAL_STATUSES:  # a late message must not reopen a finished job
            data["status"] = stage

    mutate_task(task_id, change)

    if record:
        where = f" | chunk {chunk}/{total}" if chunk else ""
        log.info("[job %s] %s | %s%s %s (%s%%)", task_id[:8], stage, step, where, msg, percent)


def set_module(task_id: str, name: str, state: str, error: Optional[str] = None):
    """waiting -> queued -> running -> done | failed | skipped"""

    def change(data):
        data.setdefault("modules", {})[name] = state
        if error:
            data.setdefault("module_errors", {})[name] = error
        if state in TERMINAL_MODULE_STATES:  # a finished module counts as 100% of its share
            data.setdefault("module_progress", {})[name] = 1.0
            if data.get("weights"):
                data["percent"] = _percent(data, name, 1.0)

    mutate_task(task_id, change)


def fail_task(task_id, error: str, traceback_text: str = ""):
    """Mark the whole job as failed and keep WHERE it was (the last step it started)."""

    def change(data):
        data.update(
            status="failed",
            error=error,
            failed_at=data.get("current"),
            traceback=traceback_text[-4000:],
            failed_time=_now(),
        )

    mutate_task(task_id, change)


def finish_task(task_id: str, **fields) -> str:
    """Last step of a job. Decides done / partial / failed from the module states. Returns the status."""
    final = "done"

    def change(data):
        nonlocal final
        states = list((data.get("modules") or {}).values())
        if states and all(s in ("failed", "skipped") for s in states):
            final = "failed"
            data.setdefault("error", "every module failed, see module_errors")
        elif any(s in ("failed", "skipped") for s in states):
            final = "partial"
        data.update(status=final, percent=100, finished_time=_now(), **fields)
        data.setdefault("module_progress", {})["storage"] = 1.0

    mutate_task(task_id, change)
    return final
