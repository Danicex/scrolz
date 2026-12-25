import os
from functools import lru_cache

import boto3
from botocore.config import Config

import config  # noqa: F401  (loads .env)

# how long a link works; R2 allows up to 7 days
EXPIRES = int(os.getenv("MEDIA_LINK_HOURS", "6")) * 3600


@lru_cache(maxsize=1)
def _client():
    return boto3.client(
        "s3",
        endpoint_url=os.environ["R2_ENDPOINT_URL"].strip(),
        aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"].strip(),
        aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"].strip(),
        region_name="auto",
        config=Config(signature_version="s3v4"),
    )


def r2_url(ref):
    """r2://bucket/key -> temporary signed https link. Anything else is returned unchanged."""
    if not ref or not ref.startswith("r2://"):
        return ref
    bucket, key = ref[5:].split("/", 1)
    return _client().generate_presigned_url(
        "get_object", Params={"Bucket": bucket, "Key": key}, ExpiresIn=EXPIRES
    )


def upload_cover(project_id: int, local_path: str) -> str:
    """Upload the project's cover image and return its r2://bucket/key reference."""
    import mimetypes
    from pathlib import Path

    bucket = config.R2_BUCKET_COVERS
    if not bucket:
        raise RuntimeError("R2_BUCKET_COVERS is not set in .env")
    suffix = Path(local_path).suffix or ".png"
    key = f"projects/{project_id}/cover{suffix}"
    _client().upload_file(local_path, bucket, key,
                          ExtraArgs={"ContentType": mimetypes.guess_type(local_path)[0] or "image/png"})
    return f"r2://{bucket}/{key}"


def project_out(project):
    d = project.model_dump()
    d["cover"] = r2_url(d.get("cover"))
    # video_path is a folder (r2://bucket/projects/1), not a file: use each chunk's video_url instead
    return d


def chunk_out(chunk):
    d = chunk.model_dump()
    d["audio"] = r2_url(d.get("audio"))
    d["video_url"] = r2_url(d.get("video_url"))
    d["podcast"] = r2_url(d.get("podcast"))
    return d