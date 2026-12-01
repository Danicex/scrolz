from celery_app import celery_app
from modules.base import run_module
from modules.video.service import run_video


@celery_app.task(bind=True, name="modules.video.run")
def run(self, job_id: str, project_id: int):
    return run_module("video", job_id, project_id, lambda progress: run_video(project_id, progress))
