"""PDF -> worker -> callback -> database, with the worker and R2 faked (no network, no Redis, no GPU)."""
import pymupdf
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlmodel import select

import crud
from api import worker as worker_api
from model import Chunk, Project, User, UserSettings
from task import task as task_module
from task.task_status import get_task, init_task
from utils import worker_client

TOKEN = {"X-Worker-Token": "secret-token"}


@pytest.fixture()
def client():
    app = FastAPI()
    app.include_router(worker_api.router)
    return TestClient(app)


@pytest.fixture()
def user(db):
    u = User(email="a@b.c", username="ann")
    db.add(u)
    db.commit()
    db.refresh(u)
    return u.id


def make_pdf(path, words=1100):
    doc = pymupdf.open()
    per_page = 220
    text = " ".join(f"word{i}" for i in range(words))
    parts = text.split()
    for i in range(0, len(parts), per_page):
        page = doc.new_page()
        page.insert_textbox(pymupdf.Rect(40, 40, 560, 800), " ".join(parts[i:i + per_page]), fontsize=9)
    doc.set_metadata({"title": "My Test Book"})
    doc.save(path)


@pytest.fixture()
def sent(monkeypatch):
    """Captures what would go to the worker and fakes the R2 cover upload."""
    calls = {}

    class Res:
        status_code = 202
        text = ""

        def json(self):
            return {"job_id": calls["json"]["job_id"], "status": "queued"}

    def fake_post(url, json=None, headers=None, timeout=None):
        calls.update(url=url, json=json, headers=headers)
        return Res()

    monkeypatch.setattr(worker_client.requests, "post", fake_post)
    monkeypatch.setattr(task_module, "upload_cover", lambda pid, path: f"r2://covers/projects/{pid}/cover.png")
    return calls


# ------------------------------------------------------------------ actions
def test_actions_parsing():
    assert worker_client.parse_actions(None) == worker_client.DEFAULT_ACTIONS
    assert worker_client.parse_actions('{"quiz": true}') == {"summary": False, "quiz": True, "tts": False, "video": False, "podcast": False}
    for bad in ('{"dance": true}', "not json", "[1]", '{"quiz": false}'):
        with pytest.raises(ValueError):
            worker_client.parse_actions(bad)


def test_options_follow_the_users_settings():
    s = UserSettings(user_id=1, voice="voice_3", video_template="video_tmplt_2")
    assert worker_client.options_for(s) == {"voice": "voice_3", "video_tmpl": "vt_b"}
    assert worker_client.options_for(None) == {}


# ------------------------------------------------------------------ stage 1: pdf -> worker
def test_start_job_sends_text_chunks_and_actions(db, user, tmp_path, sent):
    db.add(UserSettings(user_id=user, voice="voice_2", video_template="video_tmplt_3"))
    db.commit()
    pdf = tmp_path / "book.pdf"
    make_pdf(str(pdf))
    actions = {"summary": True, "quiz": True, "tts": True, "video": False, "podcast": True}

    out = task_module.start_job("job1", str(pdf), "book.pdf", user, actions)

    body = sent["json"]
    assert sent["url"] == "http://worker.test/jobs" and sent["headers"] == TOKEN
    assert body["job_id"] == "job1" and body["project_id"] == out["project_id"]
    assert body["callback_url"] == "https://api.example.com/worker/jobs/job1/done"
    assert body["actions"] == actions and body["options"] == {"voice": "voice_2", "video_tmpl": "vt_c"}
    assert list(body["chunks"]) == ["chunk_1", "chunk_2", "chunk_3"]  # 1100 words / 500 per chunk
    assert body["chunks"]["chunk_1"]["text"].startswith("word0 word1") and body["chunks"]["chunk_1"]["video_url"] is None

    project = db.get(Project, out["project_id"])
    assert project.title == "My Test Book" and project.cover == f"r2://covers/projects/{project.id}/cover.png"
    assert db.exec(select(Chunk)).all() == []  # chunk rows are written when the worker answers
    assert not pdf.exists()  # the temporary pdf is gone


def test_start_job_leaves_no_project_when_the_worker_refuses(db, user, tmp_path, sent, monkeypatch):
    pdf = tmp_path / "book.pdf"
    make_pdf(str(pdf))

    class Refuse:
        status_code = 503
        text = "worker is not configured"

    monkeypatch.setattr(worker_client.requests, "post", lambda *a, **k: Refuse())
    with pytest.raises(worker_client.WorkerError, match="refused"):
        task_module.start_job("job2", str(pdf), "book.pdf", user, worker_client.DEFAULT_ACTIONS)
    assert db.exec(select(Project)).all() == []
    assert not pdf.exists()


# ------------------------------------------------------------------ stage 2: callback -> database
def finished(project_id, **over):
    body = {
        "job_id": "job1", "project_id": project_id, "status": "done", "errors": {},
        "chunks": {
            "chunk_1": {"text": "one", "summary": "S1", "quiz": [{"question": "Q", "options": list("abcd"), "answer": "A"}],
                        "audio_url": "r2://audio/projects/1/chunk_1.mp3", "video_url": "r2://videos/projects/1/chunk_1.mp4",
                        "podcast_url": None},
            "chunk_2": {"text": "two", "summary": "S2", "quiz": None, "audio_url": None, "video_url": None, "podcast_url": None},
        },
    }
    body.update(over)
    return body


def new_project(db, user):
    p = crud.create_project(db, "Book", "/tmp/x.json", user)
    init_task("job1", "process_pdf", "Book", user_id=user, project_id=p.id)
    return p.id


def test_callback_needs_the_token(client, db, user):
    pid = new_project(db, user)
    assert client.post("/worker/jobs/job1/done", json=finished(pid)).status_code == 401
    assert client.post("/worker/jobs/job1/done", json=finished(pid), headers={"X-Worker-Token": "nope"}).status_code == 401


def test_callback_fails_closed_without_a_configured_token(client, db, user, monkeypatch):
    monkeypatch.setattr("config.WORKER_TOKEN", "")
    pid = new_project(db, user)
    assert client.post("/worker/jobs/job1/done", json=finished(pid), headers={"X-Worker-Token": ""}).status_code == 503


def test_callback_writes_the_chunks_and_finishes_the_task(client, db, user):
    pid = new_project(db, user)
    res = client.post("/worker/jobs/job1/done", json=finished(pid), headers=TOKEN)
    assert res.status_code == 200 and res.json()["stored"] is True

    db.expire_all()
    rows = {c.key: c for c in crud.get_project_chunks(db, pid)}
    c1 = rows["chunk_1"]
    assert (c1.index, c1.text, c1.summarized_text) == (1, "one", "S1")
    assert c1.audio.endswith("chunk_1.mp3") and c1.video_url.endswith("chunk_1.mp4") and c1.quiz[0]["answer"] == "A"
    assert rows["chunk_2"].quiz == [] and rows["chunk_2"].audio is None
    assert db.get(Project, pid).video_path == f"r2://videos/projects/{pid}"

    task = get_task("job1")
    assert task["status"] == "done" and task["percent"] == 100


def test_callback_twice_does_not_duplicate_or_wipe(client, db, user):
    pid = new_project(db, user)
    client.post("/worker/jobs/job1/done", json=finished(pid), headers=TOKEN)
    again = finished(pid)
    again["chunks"]["chunk_1"]["summary"] = None  # a null never erases what is stored
    assert client.post("/worker/jobs/job1/done", json=again, headers=TOKEN).status_code == 200

    db.expire_all()
    rows = crud.get_project_chunks(db, pid)
    assert len(rows) == 2 and next(c for c in rows if c.key == "chunk_1").summarized_text == "S1"
    from model import UserActivity
    assert len(db.exec(select(UserActivity)).all()) == 1  # "created project" is logged once


def test_podcast_link_is_stored(client, db, user):
    pid = new_project(db, user)
    body = finished(pid)
    body["chunks"]["chunk_1"]["podcast_url"] = "r2://audio/projects/1/chunk_1_podcast.mp3"
    client.post("/worker/jobs/job1/done", json=body, headers=TOKEN)
    db.expire_all()
    assert crud.get_project_chunks(db, pid)[0].podcast.endswith("_podcast.mp3")


def test_failed_job_removes_the_empty_project(client, db, user):
    pid = new_project(db, user)
    body = {"job_id": "job1", "project_id": pid, "status": "failed", "chunks": {"chunk_1": {"text": "one"}},
            "errors": {"chunk_1.tts": "RuntimeError: boom"}}
    res = client.post("/worker/jobs/job1/done", json=body, headers=TOKEN)
    assert res.status_code == 200 and res.json()["stored"] is False
    db.expire_all()
    assert db.get(Project, pid) is None
    task = get_task("job1")
    assert task["status"] == "failed" and "boom" in task["error"]


def test_partial_job_keeps_what_worked_and_reports_errors(client, db, user):
    pid = new_project(db, user)
    body = finished(pid, status="partial", errors={"chunk_2.quiz": "ValueError: no quiz"})
    assert client.post("/worker/jobs/job1/done", json=body, headers=TOKEN).status_code == 200
    task = get_task("job1")
    assert task["status"] == "done" and task["errors"] == {"chunk_2.quiz": "ValueError: no quiz"}


def test_result_for_a_deleted_project_is_accepted_and_dropped(client, db, user):
    pid = new_project(db, user)
    crud.delete_project(db, pid)
    res = client.post("/worker/jobs/job1/done", json=finished(pid), headers=TOKEN)
    assert res.status_code == 200 and res.json()["stored"] is False  # 2xx: the worker must stop retrying


def test_wrong_ids_are_rejected(client, db, user):
    pid = new_project(db, user)
    assert client.post("/worker/jobs/other/done", json=finished(pid), headers=TOKEN).status_code == 400
    assert client.post("/worker/jobs/job1/done", json=finished(pid + 1), headers=TOKEN).status_code == 400
