"""Text -> speech with Kokoro (runs on the worker, no API). One wav per chunk. Same voice and settings as before."""
import logging
import os
import threading

import numpy as np

import config
from utils import ChunkContext, download, split_text

log = logging.getLogger(__name__)

_kokoro = None
_lock = threading.Lock()  # the model is loaded once, even if several chunks ask at the same moment


def model_paths():
    return (
        config.KOKORO_MODEL_PATH or os.path.join(config.VOICE_MODELS_DIR, "kokoro-v1.0.onnx"),
        config.KOKORO_VOICES_PATH or os.path.join(config.VOICE_MODELS_DIR, "voices-v1.0.bin"),
    )


def ensure_models():
    """Downloads the model files that are not in voice_models/ yet (a one-time ~330 MB)."""
    model, voices = model_paths()
    for path, url in ((model, config.KOKORO_MODEL_URL), (voices, config.KOKORO_VOICES_URL)):
        if not os.path.isfile(path):
            log.info("downloading %s", url)
            tmp = path + ".download"
            download(url, tmp)
            os.replace(tmp, path)  # a half-finished download is never mistaken for the model
    return model, voices


def get_kokoro():
    global _kokoro
    with _lock:
        if _kokoro is None:
            from kokoro_onnx import Kokoro  # imported here: the worker starts fast and tests need no model

            _kokoro = Kokoro(*ensure_models())
        return _kokoro


def pick_voice(options: dict) -> str:
    """The job's options["voice"] ("voice_1".."voice_5") -> a Kokoro voice name."""
    return config.KOKORO_VOICES.get(options.get("voice") or "") or config.KOKORO_DEFAULT_VOICE


def speak(text: str, voice: str, out_path: str) -> str:
    """Writes the speech for `text` to out_path (wav)."""
    import soundfile as sf

    kokoro = get_kokoro()
    parts, rate = [], 24000
    for piece in split_text(text, config.KOKORO_MAX_CHARS):
        samples, rate = kokoro.create(piece, voice=voice, speed=1.0, lang=config.KOKORO_LANG)
        pause = np.zeros(int(rate * config.KOKORO_PAUSE_SECONDS), dtype=np.float32)
        parts += [np.asarray(samples, dtype=np.float32).reshape(-1), pause]

    if not parts:
        raise ValueError("empty text, nothing to say")
    sf.write(out_path, np.concatenate(parts), rate)
    return out_path


def run(ctx: ChunkContext) -> str:
    """Returns the local wav path (migrate.py turns it into a URL)."""
    if not ctx.text:
        raise ValueError(f"{ctx.key} has no text")
    return speak(ctx.text, pick_voice(ctx.options), ctx.out_path(config.AUDIO_DIR, ".wav"))
