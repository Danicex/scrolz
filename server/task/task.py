"""Stage 1 of an upload (Celery): PDF -> project + text chunks -> sent to the video worker.

The worker does the heavy work (summary, quiz, audio, video, podcast), stores the files in R2 and then calls
POST /worker/jobs/{job_id}/done (api/worker.py), which writes the chunks into the database and marks the task done.
This task finishes as soon as the worker has accepted the job; it never waits for the video.

    app -> POST /project/upload_pdf -> run_process_pdf (this file) -> worker -> POST /worker/jobs/{id}/done -> database
"""
import logging
import os
import traceback

from sqlmodel import Session

import crud
from celery_app import celery_app
from database import engine
from task.task_status import fail_task, log_step, update_task
from utils import worker_client
from utils.process_pdf import read_pdf, save_chunks_json, split_chunks
from utils.r2_urls import upload_cover

log = logging.getLogger(__name__)
STAGE = "processing_pdf"


def make_progress(job_id):
    """Reports what the job is doing; a Redis hiccup must never kill the real job."""

    def progress(stage, step, **kwargs):
        try:
            log_step(job_id, stage, step, **kwargs)
        except Exception:
            log.exception("could not write progress")

    return progress


def remove_quietly(*paths):
    for path in paths:
        try:
            if path:
                os.remove(path)
        except OSError:
            pass


def start_job(job_id: str, pdf_path: str, filename: str, user_id: int, actions: dict, progress=None) -> dict:
    """pdf -> cover (R2) + project row + chunks json -> job sent to the worker.
    Returns {"title", "json_path", "project_id", "chunks"}. Leaves no half-made project behind when it fails."""
    progress = progress or make_progress(job_id)
    progress(STAGE, "reading_pdf", msg=filename, fraction=0.0)

    pdf = read_pdf(pdf_path, filename)
    cover_path = pdf["cover_path"]
    project_id = None
    try:
        chunks = split_chunks(pdf["text"])
        json_path = save_chunks_json(pdf["name"], chunks)
        progress(STAGE, "pdf_read", msg=f"{len(chunks)} chunks", fraction=0.3)

        with Session(engine) as session:
            project = crud.create_project(session, pdf["title"], json_path, user_id)
            project_id = project.id
            settings = crud.get_user_settings(session, user_id)
            options = worker_client.options_for(settings)

        # the cover is the API's job (the worker only makes chunk files)
        with Session(engine) as session:
            crud.set_cover(session, project_id, upload_cover(project_id, cover_path))
        progress(STAGE, "project_created", msg=f"project_id={project_id}", fraction=0.6)

        worker_client.submit_job(job_id, project_id, chunks, actions, options)
        progress(STAGE, "sent_to_worker", msg=f"{len(chunks)} chunks, actions={[a for a, on in actions.items() if on]}",
                 fraction=1.0)
    except Exception:
        if project_id is not None:  # no empty project in the user's library
            with Session(engine) as session:
                crud.delete_project(session, project_id)
        raise
    finally:
        remove_quietly(pdf_path, cover_path)

    return {"title": pdf["title"], "json_path": json_path, "project_id": project_id, "chunks": chunks}


@celery_app.task(bind=True)
def run_process_pdf(self, pdf_path: str, filename: str, user_id: int, task_id: str, actions: dict = None):
    job_id = self.request.id  # the API created the status record with this same id; the worker uses it as job_id too
    update_task(job_id, status=STAGE)
    
    try:
        result = start_job(job_id, pdf_path, filename, user_id, actions or dict(worker_client.DEFAULT_ACTIONS))
    except Exception as e:
        log.exception("[job %s] could not start", job_id[:8])
        fail_task(job_id, f"{type(e).__name__}: {e}", traceback.format_exc())
        remove_quietly(pdf_path)
        raise

    update_task(job_id, json_path=result["json_path"], project_id=result["project_id"],
                project_name=result["title"], actions=actions)
    # the worker is busy now; api/worker.py finishes the job when it calls back
    log_step(job_id, "creating_video", "waiting_for_worker", msg=f"{len(result['chunks'])} chunks", fraction=0.0)
    return {"project_id": result["project_id"], "title": result["title"]}
