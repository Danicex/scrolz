import os

from dotenv import load_dotenv

load_dotenv()  # reads .env

# every folder is absolute, so the API and the Celery worker agree
# no matter which folder they were started from
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
BASE_URL = os.getenv("BASE_URL")
POSTGRES_URL = os.getenv("POSTGRES_URL")
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")

# LLM (OpenAI), used by the AI chat. Summary, quiz, podcast and video are made on the video worker.
LLM_MODEL = os.getenv("LLM_MODEL", "gpt-4o-mini")

# ---------- video worker (the vid-pipeline Docker image running on Vast.ai) ----------
VIDEO_WORKER_URL = os.getenv("VIDEO_WORKER_URL", "").rstrip("/")  # e.g. http://<vast ip>:<port>
WORKER_TOKEN = os.getenv("WORKER_TOKEN", "")  # the same secret as WORKER_TOKEN on the worker
# the address the WORKER uses to reach THIS API (it posts the finished job there). Must be reachable from the internet.
CALLBACK_BASE_URL = (os.getenv("CALLBACK_BASE_URL") or BASE_URL or "").rstrip("/")
WORKER_SUBMIT_TIMEOUT = int(os.getenv("WORKER_SUBMIT_TIMEOUT", "30"))

# ---------- Cloudflare R2 (covers are uploaded here by the API; videos/audio by the worker) ----------
R2_BUCKET_COVERS = os.getenv("R2_BUCKET_COVERS", "").strip()
R2_BUCKET_VIDEOS = os.getenv("R2_BUCKET_VIDEOS", "").strip()  # only used to build projects.video_path

# temporary folders (a PDF and its cover live here only while the job is being prepared)
JSON_DIR = os.path.join(BASE_DIR, "json")
IMAGES_DIR = os.path.join(BASE_DIR, "images")
PROCESS_PDF_DIR = os.path.join(BASE_DIR, "process_pdf")

for folder in (JSON_DIR, IMAGES_DIR, PROCESS_PDF_DIR):
    os.makedirs(folder, exist_ok=True)

JWT_SECRET = os.getenv("JWT_SECRET")
JWT_EXPIRE_MINUTES = int(os.getenv("JWT_EXPIRE_MINUTES", str(60 * 24 * 7)))  # 7 days
CLERK_SECRET_KEY = os.getenv("CLERK_SECRET_KEY")
CLERK_ISSUER = os.getenv("CLERK_ISSUER", "").rstrip("/")
