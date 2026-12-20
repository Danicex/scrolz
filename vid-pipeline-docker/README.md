# vid-pipeline-docker

The GPU worker for Scrolz. The backend sends it the chunks json + an actions object; it makes the summaries, quizzes,
voice-overs, podcasts and videos, uploads the files to R2 and sends the json back with links.

```
Flutter app -> backend (FastAPI + db) --POST /jobs--> this worker (Docker on Vast.ai)
                       ^                                      |
                       +------ callback: json with r2:// links +
```

## Folders

| Folder / file | What it does |
|---|---|
| `main.py` | the API + dispatcher: reads the actions object, runs only what is asked, in order |
| `config.py` | settings and **every temporary output folder** (`output/audio`, `podcast`, `video`, `assets`, `json`) |
| `migrate.py` | uploads temporary files to R2, puts `r2://bucket/key` in the json, deletes the temporary files |
| `utils.py` | LLM calls, `ChunkContext`, audio joining, retries |
| `tts/` | text -> wav with **Kokoro** (runs on the worker, no API key). Model files are downloaded into `voice_models/` on first use |
| `create_podcast/` | LLM script (Alisha + Steve) -> ElevenLabs text-to-dialogue -> mp3 (the only ElevenLabs use) |
| `create_quiz/`, `generate_summary/` | LLM |
| `create_video/` | Whisper beats -> stock pictures (Pixabay) -> captions -> ffmpeg template. Your existing code. |
| `caption_font/` | caption font |
| `voice_models/` | Kokoro and Whisper model files are cached here (mount it as a volume so they download only once) |

Every feature is `run(ctx) -> value`. To add a feature: make a folder with `run(ctx)`, add one line to `ACTIONS` in `main.py`.

## The contract

`POST /jobs` with header `X-Worker-Token`:

```json
{
  "job_id": "abc123",
  "project_id": 42,
  "chunks": { "chunk_1": {"text": "...", "video_url": null, "audio_url": null, "quiz": null, "summary": null, "podcast_url": null} },
  "actions": {"summary": true, "quiz": true, "tts": true, "video": true, "podcast": false},
  "options": {"voice": "voice_1", "video_tmpl": "vt_a"},
  "callback_url": "https://your-backend/jobs/abc123/done"
}
```

The answer is `202` right away. When the job ends the worker POSTs this to `callback_url` (with the same `X-Worker-Token`):

```json
{"job_id": "abc123", "project_id": 42, "status": "done | partial | failed",
 "chunks": { "chunk_1": {"text": "...", "video_url": "r2://scrolz-videos/projects/42/chunk_1.mp4", "audio_url": "r2://...", "quiz": [...], "summary": "...", "podcast_url": null} },
 "errors": { "chunk_2.podcast": "RuntimeError: ..." }}
```

Rules worth knowing:
- **video needs audio.** `video: true` with `tts: false` still runs tts for chunks that have no `audio_url`.
- **Nothing is made twice.** An action only runs for chunks where its field is empty. To regenerate, send the field as `null`.
- **A failure never loses the rest.** The failed field is `null` and listed in `errors`; `status` is `partial`.
- If the callback cannot be delivered (5 tries), the json stays on the worker: `GET /jobs/{job_id}/result`, then `DELETE /jobs/{job_id}` once saved.
- `GET /jobs/{job_id}` gives `status` and `progress` (`{stage, done, total}`).
- The worker refuses a job it cannot finish (`503` with `missing_env`) and runs closed when `WORKER_TOKEN` is not set.

## Run it

```bash
cp .env.example .env                  # fill it in
cp -r <scrolz>/server/create_video/second_videos/. create_video/second_videos/   # the clips for the template's bottom area
pip install -r requirements.txt       # needs ffmpeg installed
uvicorn main:app --port 8000
pytest -q                             # no keys or GPU needed (everything external is faked, ffmpeg is real)
```

## Docker -> Vast.ai

```bash
docker build -t YOUR_DOCKERHUB/vid-pipeline:1 .
docker push YOUR_DOCKERHUB/vid-pipeline:1
```

On Vast.ai: create a template from that image, open port `8000`, set the `.env` values as environment variables,
and pick a GPU with enough VRAM for Whisper (`base` needs little). Kokoro runs on the CPU (`onnxruntime`), like your current setup; mount a volume at `/data` so the ~330 MB of model files are downloaded once, not on every start. Use the "Docker ENTRYPOINT" launch mode so the image's
`CMD` starts the server (or run `uvicorn main:app --host 0.0.0.0 --port 8000` as the on-start command).
The instance page shows the public IP and the external port mapped to 8000: that is the worker's URL for the backend.
Stop the instance when it is idle, it is billed while it exists.

## Backend side (scrolz/server), still to do

1. Instead of the Celery video stage: chunk the PDF as today, then `POST {WORKER_URL}/jobs` with the contract above.
2. Add the `callback_url` endpoint: check `X-Worker-Token`, write each chunk's fields to the db, mark the job done.
3. Voices: `voice_1`..`voice_5` all map to `af_heart` (what the app used so far). Set `KOKORO_VOICE_2=am_adam` etc. to differ.
4. Column names change: `audio` -> `audio_url`, `summarized_text` -> `summary`, and a new `podcast_url`.
