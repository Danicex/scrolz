"""Chunk text -> a two-person podcast (Alisha hosts, Steve co-hosts) as one mp3.

Step 1: the LLM writes the conversation. Step 2: ElevenLabs text-to-dialogue voices it
(max ~2,000 characters per request, so the script goes out in batches and the audio is joined).
"""
import logging

import config
from utils import ChunkContext, ask_llm_json, concat_audio, post_with_retry

log = logging.getLogger(__name__)

API = "https://api.elevenlabs.io/v1/text-to-dialogue"
SPEAKERS = ("alisha", "steve")


def generate_script(text: str) -> list:
    """[{"text": "...", "voice_id": "..."}] in speaking order."""
    lines = ask_llm_json(
        "Turn this text into a podcast conversation. Alisha is the host, Steve is the co-host. "
        "Keep each line under 500 characters. Reply with ONLY a JSON array like "
        '[{"speaker": "alisha", "text": "..."}]\n\nText:\n' + text,
        max_tokens=3000,
    )
    if not isinstance(lines, list):
        raise ValueError("could not generate a podcast script")

    script = []
    for n, line in enumerate(lines):
        if not isinstance(line, dict) or not str(line.get("text", "")).strip():
            continue
        speaker = str(line.get("speaker", "")).lower()
        if speaker not in SPEAKERS:  # the model invented a name: alternate the two voices
            speaker = SPEAKERS[n % 2]
        script.append({"text": str(line["text"]).strip()[:1900], "voice_id": config.PODCAST_VOICES[speaker]})
    if not script:
        raise ValueError("the podcast script was empty")
    return script


def split_batches(lines, limit):
    batch, size = [], 0
    for line in lines:
        if batch and size + len(line["text"]) > limit:
            yield batch
            batch, size = [], 0
        batch.append(line)
        size += len(line["text"])
    if batch:
        yield batch


def run(ctx: ChunkContext) -> str:
    """Returns the local mp3 path."""
    if not ctx.text:
        raise ValueError(f"{ctx.key} has no text")
    missing = [name for name, voice in config.PODCAST_VOICES.items() if not voice]
    if missing:
        raise RuntimeError(f"set ALISHA_VOICE_ID and STEVE_VOICE_ID (missing: {', '.join(missing)})")

    out_path = ctx.out_path(config.PODCAST_DIR, ".mp3")
    parts = []
    for n, batch in enumerate(split_batches(generate_script(ctx.text), config.ELEVENLABS_DIALOGUE_MAX_CHARS)):
        res = post_with_retry(
            API,
            params={"output_format": config.ELEVENLABS_OUTPUT_FORMAT},
            headers={"xi-api-key": config.ELEVENLABS_API_KEY, "Content-Type": "application/json"},
            json={"inputs": batch, "model_id": config.ELEVENLABS_DIALOGUE_MODEL},
            timeout=300,
        )
        part = f"{out_path}.part{n}"
        with open(part, "wb") as f:
            f.write(res.content)
        parts.append(part)
    return concat_audio(parts, out_path)
