import json
import os
import shutil
import uuid
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

import crud
from authentication.auth import CurrentUser
from celery_app import celery_app
from config import PROCESS_PDF_DIR
from database import SessionDep
from modules.pipeline import start_modules
from modules.registry import ModulesRequest, make_plan, parse_modules
from task.task_status import get_task, init_task


from utils.r2_urls import project_out, r2_url

router = APIRouter(prefix="/project", tags=["scrolz-api"])


def get_owned(session: SessionDep, project_id: int, user_id: int):
    project = crud.get_project(session, project_id)
    if not project or project.user_id != user_id:  # 404, so ids can't be probed
        raise HTTPException(404, "Project not found")
    return project


@router.post("/upload_pdf")
def upload_pdf(
    session: SessionDep,
    user_id: CurrentUser,
    # user_id: int,
    file: UploadFile = File(...),
    modules: str | None = Form(None),
):
    """multipart form: `file`, and optionally `modules` = a JSON object saying what to create, e.g.
        {"tts": true, "video": true, "podcast": false, "quiz": true, "flashcard": false}
    Left out = tts + video + quiz (what the app got before modules existed).
    video needs tts, so asking for video switches tts on too ("auto_enabled" in the reply)."""
    if not crud.get_user(session, user_id):
        raise HTTPException(404, "User not found")

    original_name = Path(file.filename or "").name
    if not original_name.lower().endswith(".pdf"):
        raise HTTPException(400, "Only .pdf files are accepted")

    try:  # checked before the file is saved, so a bad request leaves nothing behind
        plan = make_plan(parse_modules(modules))
    except ValueError as e:
        raise HTTPException(422, str(e))

    # unique name, so two uploads with the same file name never overwrite each other
    os.makedirs(PROCESS_PDF_DIR, exist_ok=True)
    pdf_path = os.path.join(PROCESS_PDF_DIR, f"{uuid.uuid4().hex}_{original_name}")
    with open(pdf_path, "wb") as f:
        shutil.copyfileobj(file.file, f)

    # 1) write the status record, 2) only then queue the job with the same id
    task_id = uuid.uuid4().hex
    init_task(task_id, task_type="process_pdf", project_name=original_name, user_id=user_id, plan=plan.to_dict())

    # by name, so the API process never imports whisper / moviepy / kokoro
    celery_app.send_task("modules.ingest.run", args=[pdf_path, original_name, user_id, task_id], task_id=task_id)

    return {"task_id": task_id, "status": "pending", "modules": plan.summary()}


@router.get("/task/{task_id}")
def task_status(task_id: str, debug: bool = False):
    """Where the job is. status: pending -> processing_pdf -> (the modules) -> migrating -> done | partial | failed.

    percent    0-100
    modules    state of each requested module: waiting, queued, running, done, failed, skipped
    module_errors  why a module failed or was skipped
    partial    some modules failed, the rest are saved and usable
    current    what it is doing right now (stage, step, chunk i of n)
    events     every step so far, with time
    failed_at  the step it was on when it broke (only if failed), plus `error`
    ?debug=true also returns the Python traceback (keep this off for real users)
    """
    task = get_task(task_id)
    if not task:
        raise HTTPException(404, "Task not found (it may have expired)")
    if not debug:
        task.pop("traceback", None)
    return task


@router.get("/")
def list_projects(session: SessionDep, user_id: CurrentUser):
    return [project_out(p) for p in crud.list_projects(session, user_id)]


@router.get("/{project_id}")
def get_project(session: SessionDep, project_id: int, user_id: CurrentUser):
    return project_out(get_owned(session, project_id, user_id))


@router.get("/{project_id}/content")
def get_project_content(session: SessionDep, project_id: int, 
                        # user_id=1
                        user_id: CurrentUser
                        ):
    """Text, summary, quiz and media links per chunk, read from the database."""
    get_owned(session, project_id, user_id)
    return {
        c.key: {
            "text": c.text,
            "summarized_text": c.summarized_text,
            "quiz": c.quiz,
            "flashcards": c.flashcards or [],
            "audio": r2_url(c.audio),
            "video_url": r2_url(c.video_url),
            "project_name": c.project_name,
        }
        for c in crud.get_project_chunks(session, project_id)
    }


@router.patch("/{project_id}")
def update_project(session: SessionDep, project_id: int, title: str, user_id: CurrentUser):
    get_owned(session, project_id, user_id)
    return crud.update_project(session, project_id, title)


@router.delete("/{project_id}")
def delete_project(session: SessionDep, project_id: int, user_id: CurrentUser):
    get_owned(session, project_id, user_id)
    crud.delete_project(session, project_id)
    return {"deleted": project_id}


@router.post("/{project_id}/modules")
def run_modules(project_id: int, body: ModulesRequest, session: SessionDep, user_id: CurrentUser):
    """Create more things for a project that already exists (e.g. it was uploaded with only the quiz,
    and now the user wants the podcast). Same object as the upload: {"podcast": true, ...}.
    The pdf is not read again: everything is made from the saved text."""
    project = get_owned(session, project_id, user_id)
    chunks = crud.get_project_chunks(session, project_id)
    if not chunks:
        raise HTTPException(409, "This project has no content yet")

    # the video is built on the voice-over: reuse it if the audio files are still on this server
    already = {"tts"} if all(c.audio and os.path.isfile(c.audio) for c in chunks) else set()
    try:
        plan = make_plan(body, already_done=already, has_ingest=False)
    except ValueError as e:
        raise HTTPException(422, str(e))

    task_id = uuid.uuid4().hex
    init_task(
        task_id, task_type="run_modules", project_name=project.title, user_id=user_id,
        plan=plan.to_dict(), project_id=project_id,
    )
    start_modules(task_id, project_id)
    return {"task_id": task_id, "status": "pending", "project_id": project_id, "modules": plan.summary()}
