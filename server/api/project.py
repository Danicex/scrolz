import json
import os
import secrets
import uuid
from pathlib import Path

import pymupdf
from fastapi import APIRouter, File, Header, HTTPException, UploadFile
from pydantic import BaseModel

import billing
import crud
from authentication.auth import CurrentUser
from config import PROCESS_PDF_DIR
from database import SessionDep
from redis_client import redis_client
from task.task import run_process_pdf, run_video_pipeline
from task.task_status import get_task, init_task


from utils.r2_urls import project_out, r2_url

router = APIRouter(prefix="/project", tags=["scrolz-api"])


def get_owned(session: SessionDep, project_id: int, user_id: int):
    project = crud.get_project(session, project_id)
    if not project or project.user_id != user_id:  # 404, so ids can't be probed
        raise HTTPException(404, "Project not found")
    return project


MAX_BYTES = 10 * 1024 * 1024
WORDS_PER_CHUNK = 500  # keep in step with how your worker chunks the text
QUOTE_SECONDS = 30 * 60
WORKER_SECRET = os.environ["WORKER_SECRET"]


def count_chunks(pdf_path: str) -> int:
    with pymupdf.open(pdf_path) as doc:
        words = sum(len(page.get_text().split()) for page in doc)
    return -(-words // WORDS_PER_CHUNK)  # round up


@router.post("/quote")
async def quote(user_id: CurrentUser, file: UploadFile = File(...)):
    """Step 1: save the PDF and return the price per action. Nothing is charged."""
    original_name = Path(file.filename or "").name
    if not original_name.lower().endswith(".pdf"):
        raise HTTPException(400, "Only .pdf files are accepted")

    data = await file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "The maximum allowed size is 10 MB")

    os.makedirs(PROCESS_PDF_DIR, exist_ok=True)
    pdf_path = os.path.join(PROCESS_PDF_DIR, f"{uuid.uuid4().hex}_{original_name}")
    with open(pdf_path, "wb") as f:
        f.write(data)

    try:
        chunks = count_chunks(pdf_path)
    except Exception:
        os.remove(pdf_path)
        raise HTTPException(400, "Could not read this PDF")
    if chunks == 0:
        os.remove(pdf_path)
        raise HTTPException(400, "No text found. Scanned PDFs are not supported yet")

    quote_id = uuid.uuid4().hex
    redis_client.set(
        f"quote:{quote_id}",
        json.dumps({"user_id": user_id, "path": pdf_path, "name": original_name, "chunks": chunks}),
        ex=QUOTE_SECONDS,
    )
    return {
        "quote_id": quote_id,
        "chunks": chunks,
        "prices": {action: price * chunks for action, price in billing.PRICES.items()},
        "balance": await billing.get_balance(user_id),
    }


class StartPayload(BaseModel):
    quote_id: str
    actions: list[str]


@router.post("/start")
async def start(payload: StartPayload, session: SessionDep, user_id: CurrentUser):
    """Step 2: the user approved. Charge, then queue the job."""
    if not crud.get_user(session, user_id):
        raise HTTPException(404, "User not found")

    actions = sorted(set(payload.actions))
    if not actions or any(a not in billing.PRICES for a in actions):
        raise HTTPException(400, "Unknown action")

    # read and delete in one step, so a double tap cannot start two jobs
    key = f"quote:{payload.quote_id}"
    raw = redis_client.getdel(key)
    if not raw:
        raise HTTPException(409, "This quote was already used or has expired")
    data = json.loads(raw)
    if data["user_id"] != user_id:
        redis_client.set(key, raw, ex=QUOTE_SECONDS)
        raise HTTPException(404, "Quote not found")

    # after an unclear billing error, a retry must use the same selection
    actions = data.get("actions", actions)
    cost = sum(billing.PRICES[a] for a in actions) * data["chunks"]
    task_id = payload.quote_id

    try:
        await billing.charge(user_id, cost, task_id)
    except HTTPException as error:
        if error.status_code != 402:  # we may have charged, so lock the selection
            data["actions"] = actions
        redis_client.set(key, json.dumps(data), ex=QUOTE_SECONDS)
        raise

    try:
        init_task(task_id, task_type="process_pdf", project_name=data["name"], user_id=user_id)
        run_process_pdf.apply_async(
            args=[data["path"], data["name"], user_id, task_id, actions], task_id=task_id
        )
    except Exception:
        billing.refund_job(task_id)
        raise HTTPException(503, "Could not start the job. Your tokens were returned")

    return {"task_id": task_id, "status": "pending", "cost": cost}


@router.get("/task/{task_id}")
def task_status(task_id: str):
    """Where the job is. status: pending -> processing_pdf -> creating_video -> done (or failed).

    percent    0-100
    current    what it is doing right now (stage, step, chunk i of n)
    events     every step so far, with time
    failed_at  the step it was on when it broke (only if failed), plus `error`
    """
    task = get_task(task_id)
    if not task:
        raise HTTPException(404, "Task not found (it may have expired)")
    task.pop("traceback", None)  # never send server internals to the app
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


class VideoTaskPayload(BaseModel):
    task_id: str
    original_name: str
    json_path: str
    project_id: int
    job_id: str
    user_id: int


@router.post("/complete_video_task")
def complete_video_task(param: VideoTaskPayload, x_worker_secret: str = Header("")):
    # only your worker may queue video jobs, otherwise anyone gets free GPU time
    if not secrets.compare_digest(x_worker_secret.encode(), WORKER_SECRET.encode()):
        raise HTTPException(401, "Not allowed")
    init_task(
        param.task_id,
        task_type="processing video",
        project_name=param.original_name,
        user_id=param.user_id,
    )
    run_video_pipeline.apply_async(
        args=[param.json_path, param.project_id, param.job_id],
        task_id=param.task_id,
    )
    return {
        "status": "started",
        "task_id": param.task_id,
        "project_id": param.project_id,
    }