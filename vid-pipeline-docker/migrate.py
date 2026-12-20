"""Temporary files -> Cloudflare R2 -> links in the job json.

After the features have run, every file path in the chunks (video_url, audio_url, podcast_url) points at a
temporary file under output/. migrate_chunks() uploads each one and replaces the path with an
`r2://bucket/key` reference, the same format the backend already signs for the app (utils/r2_urls.py).
cleanup_job() then deletes the temporary files.
"""
import logging
import mimetypes
import os
import shutil
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path

import boto3
from botocore.config import Config

import config
from utils import is_remote, safe_name

log = logging.getLogger(__name__)

# chunk field -> (bucket, suffix added to the chunk key in the R2 object name)
FIELDS = {
    "video_url": (lambda: config.R2_BUCKET_VIDEOS, ""),  # projects/<id>/chunk_1.mp4
    "audio_url": (lambda: config.R2_BUCKET_AUDIO, ""),  # projects/<id>/chunk_1.mp3
    "podcast_url": (lambda: config.R2_BUCKET_AUDIO, "_podcast"),  # projects/<id>/chunk_1_podcast.mp3
}


def missing_settings():
    """Names of the R2 settings that are empty (checked when a job is accepted, so a job never runs for nothing)."""
    need = {
        "R2_ENDPOINT_URL": config.R2_ENDPOINT_URL,
        "R2_ACCESS_KEY_ID": config.R2_ACCESS_KEY_ID,
        "R2_SECRET_ACCESS_KEY": config.R2_SECRET_ACCESS_KEY,
        "R2_BUCKET_VIDEOS": config.R2_BUCKET_VIDEOS,
        "R2_BUCKET_AUDIO": config.R2_BUCKET_AUDIO,
    }
    return [name for name, value in need.items() if not value]


@lru_cache(maxsize=1)
def get_client():
    return boto3.client(
        "s3",
        endpoint_url=config.R2_ENDPOINT_URL,
        aws_access_key_id=config.R2_ACCESS_KEY_ID,
        aws_secret_access_key=config.R2_SECRET_ACCESS_KEY,
        region_name="auto",
        config=Config(signature_version="s3v4", retries={"max_attempts": 3}),
    )


def upload_file(local_path: str, bucket: str, key: str) -> str:
    """Uploads one file, returns "r2://bucket/key". Raises if the file is missing."""
    p = Path(local_path)
    if not p.is_file():
        raise FileNotFoundError(f"missing file for upload: {local_path}")
    content_type = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
    get_client().upload_file(str(p), bucket, key, ExtraArgs={"ContentType": content_type})
    return f"r2://{bucket}/{key}"


def download_ref(ref: str, dest: str) -> str:
    """r2://bucket/key -> local file."""
    bucket, key = ref[5:].split("/", 1)
    get_client().download_file(bucket, key, dest)
    return dest


def migrate_chunks(project_id, chunks: dict, workers: int = 4) -> dict:
    """Uploads every local file in `chunks` and puts the r2:// reference in its place (in place).

    A file that fails to upload is set to None (a local path must never reach the database).
    Returns {"chunk_1.video_url": "error text", ...} for the failures, {} when everything went up.
    """
    jobs = []  # (chunk key, field, local path, bucket, object key)
    for ckey, chunk in chunks.items():
        for field, (bucket_of, tag) in FIELDS.items():
            path = chunk.get(field)
            if path and not is_remote(path):
                suffix = Path(path).suffix or ".bin"
                jobs.append((ckey, field, path, bucket_of(), f"projects/{project_id}/{safe_name(ckey)}{tag}{suffix}"))

    def upload(job):
        ckey, field, path, bucket, key = job
        try:
            return ckey, field, upload_file(path, bucket, key), None
        except Exception as e:  # noqa: BLE001 - one failed file must not stop the others
            log.exception("upload failed: %s", path)
            return ckey, field, None, f"{type(e).__name__}: {e}"

    errors = {}
    with ThreadPoolExecutor(workers) as pool:
        for ckey, field, ref, error in pool.map(upload, jobs):
            chunks[ckey][field] = ref
            if error:
                errors[f"{ckey}.{field}"] = f"upload failed: {error}"
    return errors


def cleanup_job(job_id: str) -> int:
    """Deletes <folder>/<job_id> in every temporary folder. Returns how many folders were removed."""
    name = safe_name(job_id)
    removed = 0
    for base in config.TEMP_DIRS:
        target = os.path.join(base, name)
        if os.path.isdir(target):
            shutil.rmtree(target, ignore_errors=True)
            removed += 1
        # stock-picture folders are "<job_id>_<chunk key>" inside assets/
    if os.path.isdir(config.ASSETS_DIR):
        for entry in os.listdir(config.ASSETS_DIR):
            if entry.startswith(f"{name}_"):
                shutil.rmtree(os.path.join(config.ASSETS_DIR, entry), ignore_errors=True)
                removed += 1
    return removed
