"""The Kokoro text-to-speech engine. Used by the tts module and by the podcast module."""
import os
import re

import numpy as np

from config import AUDIO_DIR, BASE_DIR

MODEL_PATH = os.path.join(BASE_DIR, "models", "kokoro-v1.0.onnx")
VOICES_PATH = os.path.join(BASE_DIR, "models", "voices-v1.0.bin")
VOICE = "af_heart"
LANG = "en-us"
MAX_CHARS = 300
PAUSE_SECONDS = 0.25

_kokoro = None


def get_kokoro():
    """Loads Kokoro once per worker."""
    global _kokoro
    if _kokoro is None:
        from kokoro_onnx import Kokoro

        _kokoro = Kokoro(MODEL_PATH, VOICES_PATH)
    return _kokoro


def split_text(text, max_chars=MAX_CHARS):
    """Sentences grouped into pieces of at most ~max_chars."""
    sentences = re.split(r"(?<=[.!?])\s+", text.strip())
    pieces, current = [], ""
    for sentence in sentences:
        if current and len(current) + len(sentence) + 1 > max_chars:
            pieces.append(current)
            current = sentence
        else:
            current = f"{current} {sentence}".strip()
    if current:
        pieces.append(current)
    return pieces


def synthesize(text, voice=VOICE):
    """Text -> (float32 samples, sample rate). Empty text gives no samples."""
    kokoro = get_kokoro()
    parts, rate = [], 24000
    for piece in split_text(text):
        samples, rate = kokoro.create(piece, voice=voice, speed=1.0, lang=LANG)
        pause = np.zeros(int(rate * PAUSE_SECONDS), dtype=np.float32)
        parts += [np.asarray(samples, dtype=np.float32).reshape(-1), pause]

    if not parts:
        return np.zeros(0, dtype=np.float32), rate
    return np.concatenate(parts), rate


def convert_to_speech(text, filename, project_name):
    """Text -> wav in audio/<project_name>/<filename>.wav. Returns the path."""
    import soundfile as sf

    samples, rate = synthesize(text)
    if samples.size == 0:
        raise ValueError(f"No audio generated for {filename!r} (empty text?)")

    out_dir = os.path.join(AUDIO_DIR, project_name)
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"{filename}.wav")

    sf.write(out_path, samples, rate)
    return out_path
