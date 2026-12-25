#!/bin/bash
# Starts everything for local development:
#   API (FastAPI)  -> http://localhost:$API_PORT
#   Celery worker  -> turns uploads into jobs
#   Video worker   -> the vid-pipeline Docker image, http://localhost:$WORKER_PORT
# Run from the server/ folder:  ./start.sh      (Ctrl+C stops all three)

set -e
cd "$(dirname "$0")"

API_PORT="${API_PORT:-8000}"
WORKER_PORT="${WORKER_PORT:-8001}"          # the container listens on 8000 inside; published here so it never clashes with the API
WORKER_DIR="${WORKER_DIR:-../vid-pipeline-docker}"
IMAGE="${IMAGE:-vid-pipeline}"
CONTAINER="${CONTAINER:-vid-pipeline-worker}"

# Activate virtual environment
source myenv/bin/activate

# ---- the two URLs the API needs ------------------------------------------------
# VIDEO_WORKER_URL: where the API sends jobs (the container's published port on this machine)
# CALLBACK_BASE_URL: where the CONTAINER sends results back. Inside Docker "localhost" is the container itself,
#                    so it uses host.docker.internal, which points at this machine.
# Exported values beat the ones in .env. To use your own (e.g. a tunnel), run: CALLBACK_BASE_URL=https://... ./start.sh
export VIDEO_WORKER_URL="${VIDEO_WORKER_URL:-http://localhost:$WORKER_PORT}"
export CALLBACK_BASE_URL="${CALLBACK_BASE_URL:-http://host.docker.internal:$API_PORT}"

# ---- shared secret: the same value for the API and the worker --------------------
if [ -z "$WORKER_TOKEN" ] && [ -f .env ]; then
  WORKER_TOKEN="$(grep -E '^WORKER_TOKEN=' .env | head -n1 | cut -d= -f2- | tr -d '"'"'"' ')"
fi
if [ -z "$WORKER_TOKEN" ]; then
  WORKER_TOKEN="$(openssl rand -hex 32)"
  echo "WORKER_TOKEN not set, made a temporary one for this run"
fi
export WORKER_TOKEN

# ---- video worker (Docker) -------------------------------------------------------
if ! docker image inspect "$IMAGE" >/dev/null 2>&1; then
  echo "Building the video worker image (first run only, takes a while)..."
  docker build -t "$IMAGE" "$WORKER_DIR"
fi

WORKER_ENV=()
if [ -f "$WORKER_DIR/.env" ]; then
  WORKER_ENV=(--env-file "$WORKER_DIR/.env")   # OPENAI_API_KEY, ELEVENLABS, R2, PIXABAY ...
else
  echo "WARNING: $WORKER_DIR/.env not found, the worker will have no API keys"
fi

GPU=()
if [ "${USE_GPU:-auto}" != "0" ] && command -v nvidia-smi >/dev/null 2>&1 \
   && docker info 2>/dev/null | grep -qi "runtimes:.*nvidia"; then
  GPU=(--gpus all)
  echo "Video worker: using the GPU"
else
  echo "Video worker: running on CPU (slower)"
fi

docker rm -f "$CONTAINER" >/dev/null 2>&1 || true
docker run -d --name "$CONTAINER" \
  -p "$WORKER_PORT:8000" \
  --add-host=host.docker.internal:host-gateway \
  "${WORKER_ENV[@]}" \
  -e WORKER_TOKEN="$WORKER_TOKEN" \
  -v vid-data:/data \
  "${GPU[@]}" \
  "$IMAGE" >/dev/null

cleanup() {
  echo; echo "Stopping..."
  kill "$FASTAPI_PID" "$CELERY_PID" 2>/dev/null || true
  docker stop "$CONTAINER" >/dev/null 2>&1 || true
  docker rm "$CONTAINER" >/dev/null 2>&1 || true
}
trap cleanup EXIT INT TERM

# wait until the worker answers (up to ~2 minutes)
printf "Waiting for the video worker"
for _ in $(seq 1 60); do
  if curl -fs "http://localhost:$WORKER_PORT/health" >/dev/null 2>&1; then break; fi
  printf "."; sleep 2
done
echo

# ---- API + Celery ----------------------------------------------------------------
# --host 0.0.0.0: the container reaches the API through the host, so 127.0.0.1 only is not enough
uvicorn main:app --reload --host 0.0.0.0 --port "$API_PORT" &
FASTAPI_PID=$!

# the heavy work (whisper, tts, video) runs in the container now, Celery only prepares and sends jobs
celery -A celery_app worker --loglevel=info --concurrency=1 &
CELERY_PID=$!

echo
echo "API            http://localhost:$API_PORT"
echo "Video worker   $VIDEO_WORKER_URL   (logs: docker logs -f $CONTAINER)"
echo "Callback URL   $CALLBACK_BASE_URL/worker/jobs/<job_id>/done"
echo

# Wait for both processes (Ctrl+C stops everything)
wait "$FASTAPI_PID" "$CELERY_PID"

# flutter run --dart-define-from-file=env.json