from celery_app import celery_app
from modules.base import run_module
from modules.tts.service import run_tts


@celery_app.task(bind=True, name="modules.tts.run")
def run(self, job_id: str, project_id: int):
    return run_module("tts", job_id, project_id, lambda progress: run_tts(project_id, progress))
