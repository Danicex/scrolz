"""Chunk text -> 3 multiple-choice questions: [{"question", "options": [4 texts], "answer": "A"}]."""
from utils import ChunkContext, ask_llm_json

LETTERS = ("A", "B", "C", "D")


def _valid(q) -> bool:
    return (
        isinstance(q, dict)
        and isinstance(q.get("question"), str)
        and isinstance(q.get("options"), list)
        and len(q["options"]) == 4
        and q.get("answer") in LETTERS
    )


def run(ctx: ChunkContext) -> list:
    if not ctx.text:
        raise ValueError(f"{ctx.key} has no text")
    quiz = ask_llm_json(
        "Write 3 multiple-choice questions based on the text below. Each has exactly 4 options. "
        "Reply with ONLY a JSON array, no other text, like this:\n"
        '[{"question": "...", "options": ["A text", "B text", "C text", "D text"], "answer": "A"}]\n\n'
        "Text:\n" + ctx.text
    )
    questions = [q for q in quiz if _valid(q)] if isinstance(quiz, list) else []
    if not questions:
        raise ValueError("the model did not return a usable quiz")
    return questions
