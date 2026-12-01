from celery_app import celery_app
from modules.base import run_module
from modules.podcast.service import run_podcast


@celery_app.task(bind=True, name="modules.podcast.run")
def run(self, job_id: str, project_id: int):
    return run_module("podcast", job_id, project_id, lambda progress: run_podcast(project_id, progress))
