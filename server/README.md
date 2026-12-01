# scrolz server

## Set up
1. `pip install -r requirements.txt` (Python 3.10-3.12). Whisper also needs the `ffmpeg` program on your PATH.
2. Copy `.env.example` to `.env` and fill it in.
3. Put a few `.mp3` / `.wav` background tracks in `create_video/bg_sound/` (none = no background music).
4. Start Redis and Postgres.

## Run (two terminals, both from this folder)
```
uvicorn main:app --reload
celery -A celery_app worker -l info --concurrency=1      # Windows: add --pool=solo
```

## Flow
`POST /project/upload_pdf` (multipart form: `file`, and optionally `modules`) returns a `task_id`.
`modules` is a JSON object saying what to create:
```
{"tts": true, "video": true, "podcast": false, "quiz": true, "flashcard": false}
```
Left out = `tts` + `video` + `quiz` (the old behaviour). At least one must be true. `video` is built on the
voice-over, so asking for it switches `tts` on too; the reply says so (`modules.auto_enabled`).
A bad object (typo in a key, nothing selected) is a 422 and nothing is saved.

Poll `GET /project/task/{task_id}`:
`pending -> processing_pdf -> (the modules) -> migrating -> done | partial | failed`.
`modules` shows each one (`waiting / queued / running / done / failed / skipped`) and `module_errors` says why.
`partial` = some modules failed, everything else is saved and usable. `failed` = the pdf could not be read,
or every module failed.

`POST /project/{project_id}/modules` with the same object adds modules to a project that already exists
(e.g. the podcast for a project that was uploaded with only the quiz). The pdf is not read again.

`GET /project/{project_id}/content` returns per chunk: `text`, `summarized_text`, `quiz`, `flashcards`, `audio`, `video_url`.
`GET /project/{project_id}` has `video_path` and `podcast_path`.

Create a user first with `POST /user/?email=you@example.com`.

## Code layout
```
modules/
  registry.py   the module list, what needs what (video needs tts), the `modules` request object
  pipeline.py   starts modules when their dependencies are done; queues `storage` once, after the last one
  base.py       what every module task shares (progress, "a failure is recorded, never stops the others")
  ingest/       pdf -> chunks -> summary                      (always)
  tts/          voice-over per chunk (Kokoro)  -> chunk.audio
  quiz/         questions per chunk            -> chunk.quiz
  flashcard/    cards per chunk                -> chunk.flashcards
  podcast/      two hosts, one file            -> project.podcast_path
  video/        video per chunk (engine is create_video/)  -> chunk.video_url
  storage/      upload to R2, clean up local files, final status (always, last)
```
Each module folder has `service.py` (the work) and `tasks.py` (the Celery task, a few lines).
To add a module: a field in `ModulesRequest`, a line in `SPECS`, a new folder, and its `tasks.py` in `celery_app.py`'s `include`.

## Notes
- The database tables are created on startup, but existing tables are NOT changed. If you ran an older
  version, drop the `projects` and `chunks` tables (or use Alembic) so the new columns are added.
  To keep your data, add the two new columns instead:
  ```sql
  ALTER TABLE projects ADD COLUMN IF NOT EXISTS podcast_path VARCHAR;
  ALTER TABLE chunks   ADD COLUMN IF NOT EXISTS flashcards JSON;
  ```
- The podcast uses a second Kokoro voice (`am_michael`, set in `modules/podcast/service.py`); it must exist in `models/voices-v1.0.bin`.
- Pexels asks for a visible credit ("Photos provided by Pexels") wherever the media is shown. Free limit: 200 requests/hour.
