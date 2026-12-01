"""tts module: the voice-over of every chunk -> audio/<project>/<chunk key>.wav, path saved on the chunk."""
from sqlmodel import Session

import crud
from database import engine
from modules.tts.engine import convert_to_speech
from utils.progress import no_progress

STAGE = "tts"


def run_tts(project_id: int, progress=None) -> int:
    progress = progress or no_progress

    with Session(engine) as session:
        chunks = [(c.id, c.key, c.text, c.project_name) for c in crud.get_project_chunks(session, project_id)]
    if not chunks:
        raise ValueError(f"project {project_id} has no chunks")

    total = len(chunks)
    for i, (chunk_id, key, text, project_name) in enumerate(chunks, start=1):
        progress(STAGE, "audio", chunk=i, total=total, msg=key, fraction=(i - 1) / total)
        path = convert_to_speech(text, key, project_name)
        with Session(engine) as session:
            crud.update_chunk(session, chunk_id, audio=path)

    progress(STAGE, "finished", msg=f"{total} audio files", fraction=1.0)
    return total
