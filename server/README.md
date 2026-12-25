# scrolz server

The API takes a PDF, cuts it into text chunks and hands the heavy work (summary, quiz, audio, video, podcast)
to the **video worker** (the `vid-pipeline-docker` image, on Vast.ai). The worker stores the files in Cloudflare R2
and calls the API back; the API writes the project and its chunks into Postgres.

```
app --PDF + actions--> POST /project/upload_pdf --> Celery: cover to R2, project row, chunks.json
                                                          |  POST {VIDEO_WORKER_URL}/jobs   (chunks + actions + options)
                                                          v
                                                    video worker  (only runs the actions you asked for)
                                                          |  files -> R2, then
                                                          v  POST /worker/jobs/{job_id}/done   (X-Worker-Token)
                                                    API writes chunks into the database, task = done
```

## Set up
1. `pip install -r requirements.txt` (Python 3.10-3.12). No ffmpeg / Whisper / TTS needed here any more: the worker has them.
2. Copy `.env.example` to `.env` and fill it in. `WORKER_TOKEN` must be the same value on the worker.
3. Start Redis and Postgres.
4. **Existing database?** Tables are created on startup but never altered. Add the new column once:
   `ALTER TABLE chunks ADD COLUMN podcast VARCHAR;`
5. The worker must be able to reach this API (`CALLBACK_BASE_URL`): use a public URL or a tunnel when the API runs on your laptop.

## Run (two terminals, both from this folder)
```
uvicorn main:app --reload
celery -A celery_app worker -l info --concurrency=1      # Windows: add --pool=solo
```
Tests: `pip install pytest httpx && pytest tests -q` (no network, Redis, GPU or R2 needed).

## Flow
`POST /project/upload_pdf` (multipart: `file`, optional `actions`) returns a `task_id`.
`actions` is JSON, for example `{"summary": true, "quiz": true, "tts": true, "video": true, "podcast": false}`
(leave it out for those defaults; video needs audio, the worker adds `tts` by itself).
Poll `GET /project/task/{task_id}`: `pending -> processing_pdf -> creating_video -> done` (or `failed` with `error`).
While it is `creating_video` the response also has `worker: {stage, done, total}`.
When it is `done`, `GET /project/{project_id}/content` returns every chunk with `summarized_text`, `quiz`,
`audio`, `video_url` and `podcast` (signed links). A `partial` job (some actions failed) is still `done`;
the failures are listed in `errors` of the task.

The worker's answer, `POST /worker/jobs/{job_id}/done`, is idempotent: the worker retries until it gets a 2xx.

Create a user first with `POST /user/?email=you@example.com`.

## Chunk fields (worker -> database)
`summary` -> `summarized_text`, `audio_url` -> `audio`, `video_url` -> `video_url`, `podcast_url` -> `podcast`, `quiz` -> `quiz`.
All of them are `r2://bucket/key` references; the API turns them into signed links when it returns them.
