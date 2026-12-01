import logging
import traceback

from celery_app import celery_app
from modules.base import make_progress
from modules.storage.migrate import STAGE, migrate_project
from task.task_status import fail_task, finish_task, log_step

log = logging.getLogger(__name__)


@celery_app.task(bind=True, name="modules.storage.run")
def run(self, job_id: str, project_id: int):
    """Always the last task: queued by modules/pipeline.py once every planned module has finished."""
    try:
        result = migrate_project(project_id, progress=make_progress(job_id))
    except Exception as e:
        log.exception("[job %s] storage failed", job_id[:8])
        fail_task(job_id, f"{type(e).__name__}: {e}", traceback.format_exc())
        raise

    log_step(job_id, STAGE, "finished", msg=result["dir"] or "", fraction=1.0)
    final = finish_task(job_id, video_path=result["dir"])  # done | partial | failed, from the module states
    log.info("[job %s] finished as %s", job_id[:8], final)
    return result
