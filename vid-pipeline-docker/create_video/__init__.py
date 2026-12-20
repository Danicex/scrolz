"""Chunk -> one captioned video (mp4).

The chunk needs voice-over audio. main.py runs `tts` first when the job asks for a video
but a chunk has no audio yet, so by the time this runs ctx.chunk["audio_url"] is set.
Steps (compile_video.build_chunk): Whisper cuts the audio into beats -> a themed stock picture per beat
-> a caption per beat -> ffmpeg puts it all in the template.
"""
import itertools
import logging
import os
import random
import shutil
import tempfile

import config
from create_video.compile_video import bg_tracks, build_chunk
from create_video.theme import detect_theme
from utils import ChunkContext, download, is_remote, safe_name

log = logging.getLogger(__name__)


def _local_audio(ctx: ChunkContext) -> str:
    """The chunk's voice-over as a local file (downloaded first if it is already a link from an earlier run)."""
    audio = ctx.chunk.get("audio_url")
    if not audio:
        raise ValueError(f"{ctx.key} has no audio, so no video can be made (run the tts action)")
    if is_remote(audio):
        dest = ctx.out_path(config.AUDIO_DIR, os.path.splitext(str(audio))[1] or ".mp3")
        return download(audio, dest)
    if not os.path.isfile(audio):
        raise FileNotFoundError(f"audio file is missing: {audio}")
    return audio


def _playlist(ctx: ChunkContext):
    """Background tracks in random order, one per chunk (shared by all chunks of the job)."""
    if "playlist" not in ctx.shared:
        tracks = bg_tracks()
        random.shuffle(tracks)
        ctx.shared["playlist"] = itertools.cycle(tracks) if tracks else None
    return ctx.shared["playlist"]


def _theme(ctx: ChunkContext):
    """The job's theme (subject area, picture style, words to avoid), found once and shared by all its chunks.
    None when there is no Pixabay key, because only the picture search uses it."""
    if not config.PIXABAY_API_KEY:
        return None
    if "theme" not in ctx.shared:
        texts = ctx.shared.get("texts") or [ctx.text]
        ctx.shared["theme"] = detect_theme(texts, ctx.options.get("theme"))
        log.info("[%s] theme: %s", ctx.job_id, ctx.shared["theme"])
    return ctx.shared["theme"]


def run(ctx: ChunkContext) -> str:
    """Returns the local mp4 path."""
    audio = _local_audio(ctx)
    out_path = ctx.out_path(config.VIDEO_DIR, ".mp4")
    chunk = {
        "text": ctx.text,
        "audio": audio,
        "video_tmpl": ctx.options.get("video_tmpl"),  # None -> the default template
        "theme": _theme(ctx),
    }
    try:
        with tempfile.TemporaryDirectory(prefix="video_") as tmp:
            path, _size = build_chunk(
                ctx.key, chunk, safe_name(ctx.job_id), _playlist(ctx), tmp, out_path=out_path,
            )
    finally:  # the stock pictures are only needed while the video is being made
        shutil.rmtree(os.path.join(config.ASSETS_DIR, f"{safe_name(ctx.job_id)}_{ctx.key}"), ignore_errors=True)
    return path
