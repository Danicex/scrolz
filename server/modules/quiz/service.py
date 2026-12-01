"""quiz module: 3 multiple-choice questions per chunk -> chunk.quiz"""
from sqlmodel import Session

import crud
from database import engine
from utils.progress import no_progress
from utils.use_llm import ask_llm_json

STAGE = "quiz"


def convert_to_quiz(text):
    """List of {"question", "options", "answer"}."""
    quiz = ask_llm_json(
        "Write 3 multiple-choice questions based on the text below. "
        "Reply with ONLY a JSON array, no other text, like this:\n"
        '[{"question": "...", "options": ["A text", "B text", "C text", "D text"], "answer": "A"}]\n\n'
        "Text:\n" + text
    )
    if not isinstance(quiz, list):
        return []
    return [q for q in quiz if isinstance(q, dict) and "question" in q]


def run_quiz(project_id: int, progress=None) -> int:
    progress = progress or no_progress

    with Session(engine) as session:
        chunks = [(c.id, c.key, c.text) for c in crud.get_project_chunks(session, project_id)]
    if not chunks:
        raise ValueError(f"project {project_id} has no chunks")

    total = len(chunks)
    for i, (chunk_id, key, text) in enumerate(chunks, start=1):
        progress(STAGE, "questions", chunk=i, total=total, msg=key, fraction=(i - 1) / total)
        quiz = convert_to_quiz(text)
        with Session(engine) as session:
            crud.update_chunk(session, chunk_id, quiz=quiz)

    progress(STAGE, "finished", msg=f"{total} chunks", fraction=1.0)
    return total
