"""Runs without any API key or GPU: ElevenLabs / OpenAI / R2 / Whisper / Pixabay are replaced by fakes.
ffmpeg is real (the video test builds a real mp4).   Run:  pytest -q
"""
import json
import os
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import numpy as np
import pytest
from fastapi.testclient import TestClient

import config
import create_podcast
import create_quiz
import create_video
import generate_summary
import main
import migrate
import tts
import utils
from tts import synthesize
from utils import ChunkContext

TOKEN = "test-token"
AUTH = {"X-Worker-Token": TOKEN}


def ffprobe(path, entries):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", entries, "-of", "json", path],
        capture_output=True, text=True, check=True,
    ).stdout
    return json.loads(out)


# ------------------------------------------------------------------ planning
def chunk(**kw):
    return {"text": "hello world", "video_url": None, "audio_url": None, "quiz": None, "summary": None,
            "podcast_url": None, **kw}


def test_plan_work_adds_tts_for_video_and_skips_finished():
    chunks = {
        "chunk_1": chunk(),
        "chunk_2": chunk(summary="done already", audio_url="/x.mp3"),
        "chunk_3": chunk(video_url="r2://b/k.mp4"),
    }
    work = main.plan_work({"summary": True, "video": True, "tts": False, "quiz": False}, chunks)
    assert work == {
        "summary": ["chunk_1", "chunk_3"],  # chunk_2 already has its summary
        "tts": ["chunk_1"],  # video needs audio; chunk_2 has it, chunk_3 already has its video
        "video": ["chunk_1", "chunk_2"],
    }


def test_plan_work_nothing_requested():
    assert main.plan_work({"tts": False}, {"chunk_1": chunk()}) == {}


def test_split_text_respects_limit():
    text = " ".join(["This is a sentence."] * 50)
    pieces = utils.split_text(text, 100)
    assert all(len(p) <= 100 for p in pieces) and len(pieces) > 1
    assert utils.split_text("x" * 250, 100) == ["x" * 100, "x" * 100, "x" * 50]


# ------------------------------------------------------------------ tts (Kokoro)
class FakeKokoro:
    """Stands in for the model: 1 second of tone per piece of text."""

    def __init__(self):
        self.calls = []

    def create(self, text, voice, speed, lang):
        self.calls.append((text, voice, speed, lang))
        t = np.linspace(0, 1, 24000, endpoint=False)
        return (0.2 * np.sin(2 * np.pi * 220 * t)).astype(np.float32), 24000


def test_tts_uses_kokoro_voice_pieces_and_writes_wav(monkeypatch):
    fake = FakeKokoro()
    monkeypatch.setattr(synthesize, "get_kokoro", lambda: fake)
    monkeypatch.setattr(config, "KOKORO_VOICES", {"voice_2": "am_adam"})
    monkeypatch.setattr(config, "KOKORO_MAX_CHARS", 120)

    text = " ".join(["Plants make sugar from light."] * 12)  # ~360 chars -> several pieces
    out = tts.run(ChunkContext("job1", "chunk_1", {"text": text}, {"voice": "voice_2"}))

    assert len(fake.calls) > 1 and all(c[1] == "am_adam" and c[3] == "en-us" for c in fake.calls)
    assert out.endswith("chunk_1.wav") and out.startswith(config.AUDIO_DIR)
    duration = float(ffprobe(out, "format=duration")["format"]["duration"])
    assert abs(duration - len(fake.calls) * 1.25) < 0.1  # 1s speech + 0.25s pause per piece


def test_tts_unknown_voice_falls_back_to_default(monkeypatch):
    fake = FakeKokoro()
    monkeypatch.setattr(synthesize, "get_kokoro", lambda: fake)
    monkeypatch.setattr(config, "KOKORO_VOICES", {})
    monkeypatch.setattr(config, "KOKORO_DEFAULT_VOICE", "af_heart")
    tts.run(ChunkContext("job1", "chunk_1", {"text": "Hello there."}, {"voice": "voice_9"}))
    assert fake.calls[0][1] == "af_heart"


def test_tts_downloads_only_the_missing_model_file(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "VOICE_MODELS_DIR", str(tmp_path))
    monkeypatch.setattr(config, "KOKORO_MODEL_PATH", "")
    monkeypatch.setattr(config, "KOKORO_VOICES_PATH", "")
    (tmp_path / "voices-v1.0.bin").write_bytes(b"already here")
    fetched = []
    monkeypatch.setattr(synthesize, "download", lambda url, dest: (fetched.append(url), open(dest, "wb").write(b"model")))

    model, voices = synthesize.ensure_models()
    assert fetched == [config.KOKORO_MODEL_URL]  # the voices file was not downloaded again
    assert open(model, "rb").read() == b"model" and open(voices, "rb").read() == b"already here"
    assert not any(f.name.endswith(".download") for f in tmp_path.iterdir())


# ------------------------------------------------------------------ llm modules
def test_summary_quiz_and_podcast_script(monkeypatch):
    monkeypatch.setattr(generate_summary, "ask_llm", lambda p, **k: "  A short summary.  ")
    assert generate_summary.run(ChunkContext("j", "c", {"text": "t"})) == "A short summary."

    good = {"question": "Q?", "options": ["a", "b", "c", "d"], "answer": "B"}
    bad = {"question": "Q?", "options": ["a", "b"], "answer": "Z"}
    monkeypatch.setattr(create_quiz, "ask_llm_json", lambda p, **k: [good, bad])
    assert create_quiz.run(ChunkContext("j", "c", {"text": "t"})) == [good]

    monkeypatch.setattr(config, "PODCAST_VOICES", {"alisha": "V-A", "steve": "V-S"})
    monkeypatch.setattr(create_podcast, "ask_llm_json", lambda p, **k: [
        {"speaker": "Alisha", "text": "Hi"}, {"speaker": "narrator", "text": "invented name"}, {"text": ""}])
    script = create_podcast.generate_script("t")
    assert [s["voice_id"] for s in script] == ["V-A", "V-S"]  # unknown speaker -> alternating voice, empty line dropped


# ------------------------------------------------------------------ video (real ffmpeg)
def test_video_builds_a_real_mp4(monkeypatch, sine_mp3):
    words = [{"word": w, "start": i * 0.4, "end": i * 0.4 + 0.35}
             for i, w in enumerate("plants turn sunlight and water into sugar and oxygen every single day".split())]
    monkeypatch.setattr("create_video.beats.transcribe_words", lambda path: words)
    monkeypatch.setattr(config, "PIXABAY_API_KEY", "")  # no stock pictures: black behind the captions

    ctx = ChunkContext("vidjob", "chunk_1", {"text": "plants turn sunlight", "audio_url": sine_mp3},
                       {"video_tmpl": "vt_a"})
    out = create_video.run(ctx)

    info = ffprobe(out, "stream=codec_type,width,height:format=duration")
    kinds = {s["codec_type"] for s in info["streams"]}
    assert kinds == {"video", "audio"}
    video = next(s for s in info["streams"] if s["codec_type"] == "video")
    assert (video["width"], video["height"]) == (1080, 1920)
    assert abs(float(info["format"]["duration"]) - 6.0) < 0.3
    assert out.startswith(config.VIDEO_DIR)


def test_video_without_audio_fails_clearly():
    with pytest.raises(ValueError, match="no audio"):
        create_video.run(ChunkContext("j", "chunk_1", {"text": "x", "audio_url": None}))


# ------------------------------------------------------------------ the whole job through the API
class Receiver:
    """A tiny backend: remembers the callbacks it gets."""

    def __init__(self, fail=False):
        self.calls = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.calls.append((dict(self.headers), body))
                self.send_response(500 if fail else 200)
                self.end_headers()

            def log_message(self, *a):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/done"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self):
        self.server.shutdown()


@pytest.fixture
def worker(monkeypatch):
    for name, value in {
        "WORKER_TOKEN": TOKEN, "ELEVENLABS_API_KEY": "k",
        "R2_ENDPOINT_URL": "https://r2.test", "R2_ACCESS_KEY_ID": "a", "R2_SECRET_ACCESS_KEY": "s",
        "R2_BUCKET_VIDEOS": "vids", "R2_BUCKET_AUDIO": "auds",
    }.items():
        monkeypatch.setattr(config, name, value)
    monkeypatch.setattr(config, "PODCAST_VOICES", {"alisha": "A", "steve": "S"})
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setattr(config, "CALLBACK_RETRIES", 2)
    monkeypatch.setattr(main.time, "sleep", lambda s: None)
    main.JOBS.clear()

    uploads = []

    def fake_upload(local_path, bucket, key):
        assert open(local_path, "rb").read()  # the file really exists while it is uploaded
        uploads.append((bucket, key))
        return f"r2://{bucket}/{key}"

    monkeypatch.setattr(migrate, "upload_file", fake_upload)

    def write(ctx, folder, suffix):
        path = ctx.out_path(folder, suffix)
        open(path, "wb").write(b"data-" + ctx.key.encode())
        return path

    monkeypatch.setattr(generate_summary, "run", lambda ctx: f"summary of {ctx.key}")
    monkeypatch.setattr(create_quiz, "run", lambda ctx: [{"question": "Q", "options": list("abcd"), "answer": "A"}])
    monkeypatch.setattr(tts, "run", lambda ctx: write(ctx, config.AUDIO_DIR, ".wav"))
    monkeypatch.setattr(create_video, "run", lambda ctx: write(ctx, config.VIDEO_DIR, ".mp4"))

    def podcast(ctx):
        if ctx.key == "chunk_2":
            raise RuntimeError("elevenlabs said no")
        return write(ctx, config.PODCAST_DIR, ".mp3")

    monkeypatch.setattr(create_podcast, "run", podcast)
    return TestClient(main.app), uploads


def wait_finished(client, job_id, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        job = client.get(f"/jobs/{job_id}", headers=AUTH).json()
        if job["progress"]["stage"] == "finished":
            return job
        time.sleep(0.05)
    raise AssertionError(f"job did not finish: {job}")


def job_body(job_id, callback_url, actions):
    return {
        "job_id": job_id, "project_id": 7,
        "chunks": {"chunk_1": {"text": "one"}, "chunk_2": {"text": "two"}},
        "actions": actions, "options": {"voice": "voice_1"}, "callback_url": callback_url,
    }


def test_full_job_partial_failure_migrates_calls_back_and_cleans_up(worker):
    client, uploads = worker
    backend = Receiver()
    try:
        # video=true but tts=false: the worker must run tts by itself
        actions = {"summary": True, "quiz": True, "tts": False, "video": True, "podcast": True}
        res = client.post("/jobs", json=job_body("jobA", backend.url, actions), headers=AUTH)
        assert res.status_code == 202
        job = wait_finished(client, "jobA")
    finally:
        backend.stop()

    assert job["status"] == "partial" and job["delivered"] is True
    assert list(job["errors"]) == ["chunk_2.podcast"]

    headers, payload = backend.calls[0]
    assert headers["X-Worker-Token"] == TOKEN
    assert payload["status"] == "partial" and payload["project_id"] == 7
    c1, c2 = payload["chunks"]["chunk_1"], payload["chunks"]["chunk_2"]
    assert c1["video_url"] == "r2://vids/projects/7/chunk_1.mp4"
    assert c1["audio_url"] == "r2://auds/projects/7/chunk_1.wav"  # tts ran because video needed it
    assert c1["podcast_url"] == "r2://auds/projects/7/chunk_1_podcast.mp3"
    assert c1["summary"] == "summary of chunk_1" and c1["quiz"][0]["answer"] == "A"
    assert c2["podcast_url"] is None  # the failed one is null, not a path
    assert len(uploads) == 5  # c1: video+audio+podcast, c2: video+audio
    assert config.OUTPUT_DIR not in json.dumps(payload)  # no local path leaked

    # temporary files and the delivered json are gone
    assert not any(os.path.exists(os.path.join(f, "jobA")) for f in config.TEMP_DIRS)
    assert not os.path.exists(main.result_path("jobA"))


def test_only_requested_actions_run(worker):
    client, uploads = worker
    backend = Receiver()
    try:
        client.post("/jobs", json=job_body("jobB", backend.url, {"summary": True}), headers=AUTH)
        job = wait_finished(client, "jobB")
    finally:
        backend.stop()
    chunks = backend.calls[0][1]["chunks"]
    assert job["status"] == "done" and uploads == []
    assert chunks["chunk_1"]["audio_url"] is None and chunks["chunk_1"]["video_url"] is None
    assert chunks["chunk_1"]["summary"] == "summary of chunk_1"


def test_callback_failure_keeps_result_for_pulling(worker):
    client, _ = worker
    backend = Receiver(fail=True)
    try:
        client.post("/jobs", json=job_body("jobC", backend.url, {"tts": True}), headers=AUTH)
        job = wait_finished(client, "jobC")
    finally:
        backend.stop()
    assert job["status"] == "done" and job["delivered"] is False
    assert len(backend.calls) == 2  # CALLBACK_RETRIES
    pulled = client.get("/jobs/jobC/result", headers=AUTH).json()
    assert pulled["chunks"]["chunk_1"]["audio_url"].startswith("r2://auds/")
    assert client.delete("/jobs/jobC", headers=AUTH).status_code == 200
    assert client.get("/jobs/jobC", headers=AUTH).status_code == 404


def test_resending_a_job_does_not_run_it_twice(worker):
    client, uploads = worker
    body = job_body("jobD", None, {"tts": True})
    assert client.post("/jobs", json=body, headers=AUTH).status_code == 202
    wait_finished(client, "jobD")
    n = len(uploads)
    assert client.post("/jobs", json=body, headers=AUTH).status_code == 200
    assert len(uploads) == n


def test_auth_validation_and_missing_config(worker, monkeypatch):
    client, _ = worker
    body = job_body("jobE", None, {"tts": True})
    assert client.post("/jobs", json=body).status_code == 401
    assert client.post("/jobs", json=body, headers={"X-Worker-Token": "wrong"}).status_code == 401
    assert client.get("/health").status_code == 200  # no token needed

    bad = job_body("jobE", None, {"teleport": True})
    assert client.post("/jobs", json=bad, headers=AUTH).status_code == 422
    bad = job_body("../etc", None, {"tts": True})
    assert client.post("/jobs", json=bad, headers=AUTH).status_code == 422

    monkeypatch.setattr(config, "R2_BUCKET_AUDIO", "")
    res = client.post("/jobs", json=body, headers=AUTH)  # tts needs no key (Kokoro), but R2 is needed
    assert res.status_code == 503 and res.json()["detail"]["missing_env"] == ["R2_BUCKET_AUDIO"]
    monkeypatch.setattr(config, "R2_BUCKET_AUDIO", "auds")

    monkeypatch.setattr(config, "ELEVENLABS_API_KEY", "")  # the podcast does need ElevenLabs
    res = client.post("/jobs", json=job_body("jobE", None, {"podcast": True}), headers=AUTH)
    assert res.status_code == 503 and "ELEVENLABS_API_KEY" in res.json()["detail"]["missing_env"]

    monkeypatch.setattr(config, "WORKER_TOKEN", "")
    assert client.post("/jobs", json=body, headers=AUTH).status_code == 503  # never runs open
