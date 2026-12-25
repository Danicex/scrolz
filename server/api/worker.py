"""The video worker calls this when a job is finished: the result goes into the database.

    POST /worker/jobs/{job_id}/done        header X-Worker-Token: <WORKER_TOKEN>

Body (what the worker sends):
    {"job_id", "project_id", "status": "done" | "partial" | "failed",
     "chunks": {"chunk_1": {"text", "summary", "quiz", "audio_url", "video_url", "podcast_url"}, ...},
     "errors": {"chunk_2.quiz": "..."}}

The worker retries until it gets a 2xx, so this must be safe to run twice (it is: chunks are upserted).
A 5xx makes the worker try again later; anything the worker could never fix by retrying answers 2xx.
"""
import hmac
import logging
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

import config
import crud
from database import SessionDep
from model import ActivityType
from task.task_status import fail_task, get_task, log_step, update_task
from utils.project_context import invalidate_project

log = logging.getLogger(__name__)
router = APIRouter(prefix="/worker", tags=["worker"])


def require_token(x_worker_token: Optional[str] = Header(default=None)):
    if not config.WORKER_TOKEN:  # fail closed: no secret configured = nobody gets in
        raise HTTPException(503, "WORKER_TOKEN is not set on the API")
    if not x_worker_token or not hmac.compare_digest(x_worker_token, config.WORKER_TOKEN):
        raise HTTPException(401, "bad worker token")


class WorkerResult(BaseModel):
    job_id: str
    project_id: int
    status: str  # done | partial | failed
    chunks: dict[str, dict] = Field(default_factory=dict)
    errors: dict[str, str] = Field(default_factory=dict)


@router.post("/jobs/{job_id}/done", dependencies=[Depends(require_token)])
def job_done(job_id: str, body: WorkerResult, session: SessionDep):
    if body.job_id != job_id:
        raise HTTPException(400, "job_id in the url and in the body differ")

    task = get_task(job_id)  # None once Redis forgot it (24h); the project id in the body is still good then
    if task and task.get("project_id") not in (None, body.project_id):
        raise HTTPException(400, "this job belongs to another project")

    project = crud.get_project(session, body.project_id)
    if not project:  # the user deleted it while it was processing: nothing to store, and nothing to retry
        log.warning("[job %s] project %s is gone, result dropped", job_id[:8], body.project_id)
        return {"stored": False, "reason": "project not found"}

    errors = body.errors
    if body.status == "failed" or not crud.has_content(body.chunks):
        crud.delete_project(session, project.id)  # no empty project in the library
        fail_task(job_id, "; ".join(f"{k}: {v}" for k, v in list(errors.items())[:5]) or f"worker status {body.status}")
        update_task(job_id, errors=errors)
        return {"stored": False, "reason": "the worker produced nothing"}

    first_time = not task or task.get("status") != "done"
    crud.save_worker_result(session, project.id, body.chunks, project_name=project.title)
    if any(c.get("video_url") for c in body.chunks.values() if isinstance(c, dict)) and config.R2_BUCKET_VIDEOS:
        crud.set_video_path(session, project.id, f"r2://{config.R2_BUCKET_VIDEOS}/projects/{project.id}")
    invalidate_project(project.id)  # the AI chat keeps a Redis copy of the chunks

    log_step(job_id, "creating_video", "finished", msg=f"{len(body.chunks)} chunks saved", fraction=1.0)
    update_task(job_id, status="done", percent=100, errors=errors, worker_status=body.status)

    if first_time:
        crud.log_activity(session, project.user_id, ActivityType.CREATED_PROJECT,
                          project_id=project.id, data={"title": project.title})
    return {"stored": True, "chunks": len(body.chunks), "errors": len(errors)}
