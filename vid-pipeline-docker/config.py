"""Everything configurable lives here: secrets (from .env / the container's environment) and every folder path.

Output folders are TEMPORARY. A job writes its tts audio, podcast audio and videos here,
migrate.py uploads them to R2, and then they are deleted.
"""
import os

from dotenv import load_dotenv

load_dotenv()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def _int(name, default):
    return int(os.getenv(name, str(default)))


# ---------------------------------------------------------------- security
# The backend sends this in the X-Worker-Token header; the worker sends it back on the callback.
WORKER_TOKEN = os.getenv("WORKER_TOKEN", "")

# ---------------------------------------------------------------- concurrency
MAX_CONCURRENT_JOBS = _int("MAX_CONCURRENT_JOBS", 1)  # whole jobs at once (keep 1 unless the GPU has room)
IO_WORKERS = _int("IO_WORKERS", 3)  # parallel LLM / ElevenLabs calls inside one job

# ---------------------------------------------------------------- LLM (summary, quiz, podcast script, visual queries)
LLM_MODEL = os.getenv("LLM_MODEL", "gpt-4o-mini")  # OPENAI_API_KEY is read by the openai library itself

# ---------------------------------------------------------------- tts: Kokoro (runs on the worker, no API key)
# The model files live in voice_models/ (VOICE_MODELS_DIR). A missing file is downloaded on first use.
KOKORO_MODEL_PATH = os.getenv("KOKORO_MODEL_PATH", "")  # default: <VOICE_MODELS_DIR>/kokoro-v1.0.onnx
KOKORO_VOICES_PATH = os.getenv("KOKORO_VOICES_PATH", "")  # default: <VOICE_MODELS_DIR>/voices-v1.0.bin
KOKORO_MODEL_URL = os.getenv(
    "KOKORO_MODEL_URL",
    "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx",
)
KOKORO_VOICES_URL = os.getenv(
    "KOKORO_VOICES_URL",
    "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin",
)
KOKORO_LANG = os.getenv("KOKORO_LANG", "en-us")
KOKORO_MAX_CHARS = _int("KOKORO_MAX_CHARS", 300)  # text is spoken in pieces of about this size
KOKORO_PAUSE_SECONDS = float(os.getenv("KOKORO_PAUSE_SECONDS", "0.25"))  # silence between pieces
# the app's "voice_1".."voice_5" settings -> Kokoro voices. Your code always used af_heart, so all five start as af_heart;
# change one by setting e.g. KOKORO_VOICE_2=am_adam (other voices: af_bella, af_sarah, am_michael, bf_emma, ...)
KOKORO_DEFAULT_VOICE = os.getenv("KOKORO_DEFAULT_VOICE", "af_heart")
KOKORO_VOICES = {f"voice_{i}": os.getenv(f"KOKORO_VOICE_{i}", KOKORO_DEFAULT_VOICE) for i in range(1, 6)}

# ---------------------------------------------------------------- ElevenLabs (podcast only)
ELEVENLABS_API_KEY = os.getenv("ELEVENLABS_API_KEY", "")
ELEVENLABS_DIALOGUE_MODEL = os.getenv("ELEVENLABS_DIALOGUE_MODEL", "eleven_v3")  # podcast model
ELEVENLABS_OUTPUT_FORMAT = os.getenv("ELEVENLABS_OUTPUT_FORMAT", "mp3_44100_128")
ELEVENLABS_DIALOGUE_MAX_CHARS = _int("ELEVENLABS_DIALOGUE_MAX_CHARS", 2000)  # ElevenLabs limit per dialogue request

# podcast host and co-host
PODCAST_VOICES = {"alisha": os.getenv("ALISHA_VOICE_ID", ""), "steve": os.getenv("STEVE_VOICE_ID", "")}

# ---------------------------------------------------------------- video
PIXABAY_API_KEY = os.getenv("PIXABAY_API_KEY", "")  # stock visuals; without it the video shows black behind the captions
WHISPER_MODEL = os.getenv("WHISPER_MODEL", "base")  # word timings for captions

# ---------------------------------------------------------------- Cloudflare R2 (migrate.py)
R2_ENDPOINT_URL = os.getenv("R2_ENDPOINT_URL", "").strip()
R2_ACCESS_KEY_ID = os.getenv("R2_ACCESS_KEY_ID", "").strip()
R2_SECRET_ACCESS_KEY = os.getenv("R2_SECRET_ACCESS_KEY", "").strip()
R2_BUCKET_VIDEOS = os.getenv("R2_BUCKET_VIDEOS", "").strip()
R2_BUCKET_AUDIO = os.getenv("R2_BUCKET_AUDIO", "").strip()  # tts audio and podcast audio

# ---------------------------------------------------------------- callback to the backend
CALLBACK_RETRIES = _int("CALLBACK_RETRIES", 5)

# ---------------------------------------------------------------- folders
# OUTPUT_DIR can point at a mounted volume. Every folder is absolute.
OUTPUT_DIR = os.getenv("OUTPUT_DIR", os.path.join(BASE_DIR, "output"))
AUDIO_DIR = os.path.join(OUTPUT_DIR, "audio")  # tts          -> audio/<job_id>/chunk_1.wav
PODCAST_DIR = os.path.join(OUTPUT_DIR, "podcast")  # podcast  -> podcast/<job_id>/chunk_1.mp3
VIDEO_DIR = os.path.join(OUTPUT_DIR, "video")  # videos       -> video/<job_id>/chunk_1.mp4
ASSETS_DIR = os.path.join(OUTPUT_DIR, "assets")  # stock images/clips while a video is being built
JSON_DIR = os.path.join(OUTPUT_DIR, "json")  # finished job json, kept until the backend has it

# files that ship with the project (not temporary)
CAPTION_FONT = os.getenv("CAPTION_FONT", os.path.join(BASE_DIR, "caption_font", "Urbanist-Black.ttf"))

BG_SOUND_DIR = os.path.join(BASE_DIR, "create_video", "bg_sound")  # .mp3/.wav background tracks
SECOND_VIDEOS_DIR = os.path.join(BASE_DIR, "create_video", "second_videos")  # clips for a template's second region
VOICE_MODELS_DIR = os.getenv("VOICE_MODELS_DIR", os.path.join(BASE_DIR, "voice_models"))  # kokoro + whisper model files

# folders that hold per-job temporary files (migrate.cleanup_job removes <folder>/<job_id>)
TEMP_DIRS = (AUDIO_DIR, PODCAST_DIR, VIDEO_DIR, ASSETS_DIR)

for _folder in (*TEMP_DIRS, JSON_DIR, BG_SOUND_DIR, SECOND_VIDEOS_DIR, VOICE_MODELS_DIR):
    os.makedirs(_folder, exist_ok=True)
