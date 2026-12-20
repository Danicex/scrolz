"""Chunk text -> a 2-3 sentence summary."""
from utils import ChunkContext, ask_llm


def run(ctx: ChunkContext) -> str:
    if not ctx.text:
        raise ValueError(f"{ctx.key} has no text")
    summary = ask_llm("Summarize this text in 2-3 sentences:\n\n" + ctx.text).strip()
    if not summary:
        raise ValueError("the model returned an empty summary")
    return summary
