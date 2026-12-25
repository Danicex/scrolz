import json
import os
import shutil
import uuid
from pathlib import Path
from typing import List
from fastapi import APIRouter, File, Form, HTTPException, UploadFile

import crud
from authentication.auth import CurrentUser
from config import PROCESS_PDF_DIR
from database import SessionDep
from task.task import run_process_pdf
from task.task_status import get_task, init_task
from utils import worker_client
from utils.r2_urls import project_out, r2_url
router = APIRouter(prefix="/project", tags=["scrolz-api"])


ALLOWED_ACTIONS = ("quiz", "podcast", "tts", "summary", "video")
DEFAULT_ACTIONS = ("tts",)

def parse_actions(raw: List[str]) -> dict:
    picked = {a.strip().lower() for item in raw for a in item.split(",") if a.strip()}
    unknown = sorted(picked - set(ALLOWED_ACTIONS))
    if unknown:
        raise HTTPException(400, f"Unknown action(s) {unknown}. Allowed: {list(ALLOWED_ACTIONS)}")
    picked = picked or set(DEFAULT_ACTIONS)
    return {a: a in picked for a in ALLOWED_ACTIONS}


def get_owned(session: SessionDep, project_id: int, user_id: int):
    project = crud.get_project(session, project_id)
    if not project or project.user_id != user_id:  # 404, so ids can't be probed
        raise HTTPException(404, "Project not found")
    return project


@router.post("/upload_pdf")
def upload_pdf(
    session: SessionDep,
    user_id: CurrentUser,
    file: UploadFile = File(...),
    actions: List[str] = Form(default=list(DEFAULT_ACTIONS)),  # repeated field: actions=tts&actions=quiz
):
    actions_map = parse_actions(actions)  # validate before anything is saved
    if not crud.get_user(session, user_id):
        raise HTTPException(404, "User not found")

    original_name = Path(file.filename or "").name
    if not original_name.lower().endswith(".pdf"):
        raise HTTPException(400, "Only .pdf files are accepted")

    # unique name, so two uploads with the same file name never overwrite each other
    os.makedirs(PROCESS_PDF_DIR, exist_ok=True)
    pdf_path = os.path.join(PROCESS_PDF_DIR, f"{uuid.uuid4().hex}_{original_name}")
    with open(pdf_path, "wb") as f:
        shutil.copyfileobj(file.file, f)

    # 1) write the status record, 2) only then queue the job with the same id
    task_id = uuid.uuid4().hex
    init_task(task_id, task_type="process_pdf", project_name=original_name, user_id=user_id)
    
    run_process_pdf.apply_async(args=[pdf_path, original_name, user_id, task_id, actions_map], task_id=task_id)

    return {"task_id": task_id, "status": "pending"}


@router.get("/task/{task_id}")
def task_status(task_id: str, debug: bool = False):
    """Where the job is. status: pending -> processing_pdf -> creating_video -> done (or failed).

    percent    0-100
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

    if task.get("status") == "creating_video":  # the worker is busy: show how far it is
        remote = worker_client.job_progress(task_id)
        progress = (remote or {}).get("progress") or {}
        if progress.get("total"):
            task["percent"] = round(40 + 59 * progress.get("done", 0) / progress["total"], 1)
            task["worker"] = {"stage": progress.get("stage"), "done": progress.get("done"), "total": progress["total"]}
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
            "audio": r2_url(c.audio),
            "video_url": r2_url(c.video_url),
            "podcast": r2_url(c.podcast),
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
