"""flashcard module: study cards per chunk -> chunk.flashcards  [{"front": "...", "back": "..."}]"""
from sqlmodel import Session

import crud
from database import engine
from utils.progress import no_progress
from utils.use_llm import ask_llm_json

STAGE = "flashcard"


def convert_to_flashcards(text):
    """List of {"front", "back"}: a short question or term on the front, a short answer on the back."""
    cards = ask_llm_json(
        "Write 5 study flashcards based on the text below. "
        "front = a short question or a term, back = the answer in one or two sentences. "
        "Reply with ONLY a JSON array, no other text, like this:\n"
        '[{"front": "...", "back": "..."}]\n\n'
        "Text:\n" + text
    )
    if not isinstance(cards, list):
        return []
    return [
        {"front": c["front"].strip(), "back": c["back"].strip()}
        for c in cards
        if isinstance(c, dict) and isinstance(c.get("front"), str) and isinstance(c.get("back"), str)
        and c["front"].strip() and c["back"].strip()
    ]


def run_flashcard(project_id: int, progress=None) -> int:
    progress = progress or no_progress

    with Session(engine) as session:
        chunks = [(c.id, c.key, c.text) for c in crud.get_project_chunks(session, project_id)]
    if not chunks:
        raise ValueError(f"project {project_id} has no chunks")

    total = len(chunks)
    for i, (chunk_id, key, text) in enumerate(chunks, start=1):
        progress(STAGE, "cards", chunk=i, total=total, msg=key, fraction=(i - 1) / total)
        cards = convert_to_flashcards(text)
        with Session(engine) as session:
            crud.update_chunk(session, chunk_id, flashcards=cards)

    progress(STAGE, "finished", msg=f"{total} chunks", fraction=1.0)
    return total
