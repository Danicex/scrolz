from celery_app import celery_app
from modules.base import run_module
from modules.quiz.service import run_quiz


@celery_app.task(bind=True, name="modules.quiz.run")
def run(self, job_id: str, project_id: int):
    return run_module("quiz", job_id, project_id, lambda progress: run_quiz(project_id, progress))
