"""What every module task shares: progress reporting and the run/fail/advance wrapper."""
import logging
import traceback

from modules.pipeline import advance
from task.task_status import log_step, set_module

log = logging.getLogger(__name__)


def make_progress(job_id):
    """The function the services call to report what they are doing:
        progress("tts", "audio", chunk=2, total=5, msg="chunk_2", fraction=0.4)"""

    def progress(stage, step, **kwargs):
        try:
            log_step(job_id, stage, step, **kwargs)
        except Exception:  # a Redis hiccup must never kill the real job
            log.exception("could not write progress")

    return progress


def run_module(name: str, job_id: str, project_id: int, work) -> dict:
    """Run one module.  work(progress) does the job and raises if it can't.

    A module that fails is recorded and the rest of the job carries on, so this never raises.
    Afterwards advance() starts whatever was waiting on this module (and finishes the job if it was the last)."""
    set_module(job_id, name, "running")
    try:
        work(make_progress(job_id))
    except Exception as e:
        log.exception("[job %s] module %s failed", job_id[:8], name)
        error = f"{type(e).__name__}: {e}"
        set_module(job_id, name, "failed", error=error)
        # the traceback is kept in the event history so watch_job.py can show it
        make_progress(job_id)(name, "failed", msg=error + "\n" + traceback.format_exc()[-1500:], fraction=1.0)
        ok = False
    else:
        set_module(job_id, name, "done")
        ok = True

    advance(job_id, project_id)
    return {"module": name, "ok": ok}
