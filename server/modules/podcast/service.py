"""podcast module: one audio file for the whole project, two hosts talking about it.

  1. for every chunk the LLM writes a short conversation   [{"speaker": "A" | "B", "text": "..."}]
  2. every line is spoken with its host's voice
  3. all lines are joined into audio/<project_name>/podcast.wav  (path saved on the project)
"""
import os

import numpy as np
from sqlmodel import Session

import crud
from config import AUDIO_DIR
from database import engine
from modules.tts.engine import synthesize
from utils.progress import no_progress
from utils.use_llm import ask_llm_json

STAGE = "podcast"
HOST_VOICES = {"A": "af_heart", "B": "am_michael"}  # must exist in models/voices-v1.0.bin
LINE_PAUSE_SECONDS = 0.35


def write_script(text, is_first, is_last):
    """List of {"speaker": "A" | "B", "text": "..."} for one chunk."""
    extra = ""
    if is_first:
        extra += "Start with a short, friendly welcome to the show. "
    if is_last:
        extra += "End with a short wrap-up and goodbye. "
    lines = ask_llm_json(
        "Write a lively podcast conversation between two hosts, A and B, about the text below. "
        "6 to 10 short lines, plain spoken English (no stage directions, no emojis, no markdown). "
        "They explain the ideas to a curious listener and react to each other. " + extra +
        "Reply with ONLY a JSON array, no other text, like this:\n"
        '[{"speaker": "A", "text": "..."}, {"speaker": "B", "text": "..."}]\n\n'
        "Text:\n" + text
    )
    if not isinstance(lines, list):
        return []
    return [
        {"speaker": l["speaker"], "text": l["text"].strip()}
        for l in lines
        if isinstance(l, dict) and l.get("speaker") in HOST_VOICES
        and isinstance(l.get("text"), str) and l["text"].strip()
    ]


def run_podcast(project_id: int, progress=None) -> str:
    import soundfile as sf

    progress = progress or no_progress

    with Session(engine) as session:
        chunks = [(c.key, c.text, c.project_name) for c in crud.get_project_chunks(session, project_id)]
    if not chunks:
        raise ValueError(f"project {project_id} has no chunks")
    project_name = next((p for _, _, p in chunks if p), None)
    if not project_name:
        raise ValueError(f"project {project_id} has no project_name on its chunks")

    total = len(chunks)

    # step 1: the script (the slow LLM part: the first half of this module's progress)
    script = []
    for i, (key, text, _) in enumerate(chunks, start=1):
        progress(STAGE, "script", chunk=i, total=total, msg=key, fraction=0.5 * (i - 1) / total)
        script += write_script(text, is_first=(i == 1), is_last=(i == total))
    if not script:
        raise ValueError("the LLM did not write any podcast lines")

    # step 2: speak every line
    parts, rate = [], 24000
    for n, line in enumerate(script, start=1):
        progress(STAGE, "voices", msg=f"line {n}/{len(script)}", fraction=0.5 + 0.5 * (n - 1) / len(script), record=(n % 10 == 1))
        samples, rate = synthesize(line["text"], voice=HOST_VOICES[line["speaker"]])
        if samples.size:
            parts += [samples, np.zeros(int(rate * LINE_PAUSE_SECONDS), dtype=np.float32)]
    if not parts:
        raise ValueError("no podcast audio was generated")

    out_dir = os.path.join(AUDIO_DIR, project_name)
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, "podcast.wav")
    sf.write(out_path, np.concatenate(parts), rate)

    with Session(engine) as session:
        crud.set_podcast_path(session, project_id, out_path)

    progress(STAGE, "finished", msg=f"{len(script)} lines -> {out_path}", fraction=1.0)
    return out_path
