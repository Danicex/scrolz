import logging
import traceback

from celery_app import celery_app
from modules.base import make_progress
from modules.ingest.service import process_pdf
from modules.pipeline import start_modules
from task.task_status import fail_task, update_task

log = logging.getLogger(__name__)


@celery_app.task(bind=True, name="modules.ingest.run")
def run_ingest(self, pdf_path: str, filename: str, user_id: int, job_id: str):
    """Always the first task. When it is done the planned modules are started."""
    update_task(job_id, status="processing_pdf")

    try:
        result = process_pdf(pdf_path, filename, user_id, progress=make_progress(job_id))
    except Exception as e:
        log.exception("[job %s] ingest failed", job_id[:8])
        fail_task(job_id, f"{type(e).__name__}: {e}", traceback.format_exc())
        raise

    update_task(
        job_id,
        json_path=result["json_path"],
        project_id=result["project_id"],
        project_name=result["title"],
    )
    start_modules(job_id, result["project_id"])
    return {"project_id": result["project_id"], "json_path": result["json_path"]}
