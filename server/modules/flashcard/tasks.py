from celery_app import celery_app
from modules.base import run_module
from modules.flashcard.service import run_flashcard


@celery_app.task(bind=True, name="modules.flashcard.run")
def run(self, job_id: str, project_id: int):
    return run_module("flashcard", job_id, project_id, lambda progress: run_flashcard(project_id, progress))
