"""video module: one video per chunk, built on the tts voice-over.

The video engine itself stays in create_video/ (templates, fonts, background sounds live there).
This file only gathers its input from the database and saves the result.
"""
from sqlmodel import Session

import crud
from create_video.compile_video import compile_video
from database import engine
from model import Project
from utils.progress import no_progress

STAGE = "creating_video"


def run_video(project_id: int, progress=None) -> dict:
    progress = progress or no_progress

    with Session(engine) as session:
        project = session.get(Project, project_id)
        if not project:
            raise ValueError(f"project {project_id} not found")
        json_path = project.json_path
        chunks = {
            c.key: {"text": c.text, "audio": c.audio, "project_name": c.project_name}
            for c in crud.get_project_chunks(session, project_id)
        }
    if not chunks:
        raise ValueError(f"project {project_id} has no chunks")

    no_audio = [key for key, c in chunks.items() if not c["audio"]]
    if no_audio:
        raise ValueError(f"the video needs the tts voice-over, but these chunks have none: {', '.join(no_audio)}")

    result = compile_video(json_path, project_id, progress=progress, chunks=chunks)

    with Session(engine) as session:
        crud.set_video_path(session, project_id, result["dir"])

    if result["failed"]:  # the videos that were made are kept and still get uploaded
        raise RuntimeError(f"{len(result['failed'])} of {len(chunks)} chunk video(s) failed: {result['failed']}")
    return result
