import os

import requests

from config import AUDIO_DIR
from utils.use_llm import ask_llm_json

VOICES = {"alisha": os.getenv("ALISHA_VOICE_ID"), "steve": os.getenv("STEVE_VOICE_ID")}


def generate_podcast_script(text):
    lines = ask_llm_json(
        "Turn this text into a podcast conversation. Alisha is the host, Steve is the co-host. "
        "Keep each line under 500 characters. Reply with ONLY a JSON array like "
        '[{"speaker": "alisha", "text": "..."}]\n\nText:\n' + text
    )
    if not lines:
        raise ValueError("Could not generate podcast script")
    return [{"text": l["text"], "voice_id": VOICES[l["speaker"].lower()]} for l in lines]


def split_batches(lines, limit=2000):  # ElevenLabs limit per request
    batch, size = [], 0
    for line in lines:
        if batch and size + len(line["text"]) > limit:
            yield batch
            batch, size = [], 0
        batch.append(line)
        size += len(line["text"])
    if batch:
        yield batch


def get_tts(text, filename, project_name):
    audio = b""
    for batch in split_batches(generate_podcast_script(text)):
        res = requests.post(
            "https://api.elevenlabs.io/v1/text-to-dialogue",
            headers={"xi-api-key": os.getenv("ELEVENLABS_API_KEY")},
            json={"inputs": batch, "model_id": "eleven_v3"},
            timeout=180,
        )
        res.raise_for_status()
        audio += res.content  # mp3 parts joined

    out_dir = os.path.join(AUDIO_DIR, project_name)
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"{filename}.mp3")
    with open(path, "wb") as f:
        f.write(audio)
    return path