"""Decides which module tasks start, and when the job is finished.

How a job runs:

    ingest  (always)  pdf -> chunks -> summary, saved to the database
       |
       +-- quiz        } these have no dependencies, so they are all queued at once
       +-- flashcard   }
       +-- podcast     }
       +-- tts  --> video   (video waits for tts)
       |
    storage (always, last)  upload files to R2, clean up, set the final status

Every module task ends by calling advance(). advance() looks at the record in Redis, starts whatever
became ready, and queues `storage` exactly once when every planned module is done / failed / skipped.
A failed module never stops the others: the job ends as "partial".
"""
import logging

from celery_app import celery_app
from modules.registry import SPECS
from task.task_status import TERMINAL_MODULE_STATES, mutate_task, set_module

log = logging.getLogger(__name__)

STORAGE_TASK = "modules.storage.run"


def _send(task_name: str, args: list):
    """One place that talks to the broker. Sends by name, so the API process doesn't import the heavy modules."""
    celery_app.send_task(task_name, args=args)


def start_modules(job_id: str, project_id: int):
    """Begin the modules planned for this job (the plan is in the Redis record)."""
    advance(job_id, project_id)


def advance(job_id: str, project_id: int):
    to_start, finalize = [], False

    def decide(data):
        nonlocal finalize
        modules = data.get("modules", {})
        errors = data.setdefault("module_errors", {})

        changed = True
        while changed:  # a skipped module can make another one skip
            changed = False
            for name in data["plan"]["run"]:
                if modules.get(name) != "waiting":
                    continue
                needs = SPECS[name].requires
                states = {n: modules.get(n, "done") for n in needs}  # not in the plan = already available
                blocked = [n for n, s in states.items() if s in ("failed", "skipped")]
                if blocked:
                    modules[name] = "skipped"
                    errors[name] = f"needs {', '.join(blocked)}, which did not finish"
                    data.setdefault("module_progress", {})[name] = 1.0
                    changed = True
                elif all(s == "done" for s in states.values()):
                    modules[name] = "queued"
                    to_start.append(name)
                    changed = True

        every_module_finished = all(modules[n] in TERMINAL_MODULE_STATES for n in data["plan"]["run"])
        if every_module_finished and not data.get("storage_queued"):
            data["storage_queued"] = True
            finalize = True

    mutate_task(job_id, decide)  # decided under the lock, sent after it: two modules finishing together can't both queue storage

    for name in to_start:
        try:
            _send(SPECS[name].task, [job_id, project_id])
            log.info("[job %s] queued %s", job_id[:8], name)
        except Exception as e:
            log.exception("[job %s] could not queue %s", job_id[:8], name)
            set_module(job_id, name, "failed", error=f"could not be queued: {type(e).__name__}: {e}")
            advance(job_id, project_id)  # something may be waiting on it, or it may have been the last one
            return

    if finalize:
        _send(STORAGE_TASK, [job_id, project_id])
        log.info("[job %s] queued storage", job_id[:8])
