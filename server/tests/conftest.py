import os
import sys
import tempfile

# set BEFORE the app is imported: database.py and config.py read these at import time
_tmp = tempfile.mkdtemp()
os.environ.update({
    "POSTGRES_URL": f"sqlite:///{_tmp}/test.db",
    "VIDEO_WORKER_URL": "http://worker.test",
    "WORKER_TOKEN": "secret-token",
    "CALLBACK_BASE_URL": "https://api.example.com",
    "R2_BUCKET_COVERS": "covers",
    "R2_BUCKET_VIDEOS": "videos",
})
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402


class FakeRedis:
    """Just the calls task_status.py makes."""

    def __init__(self):
        self.data = {}

    def get(self, key):
        return self.data.get(key)

    def set(self, key, value, ex=None):
        self.data[key] = value


@pytest.fixture(autouse=True)
def fake_redis(monkeypatch):
    import task.task_status as task_status
    import utils.project_context as project_context

    fake = FakeRedis()
    monkeypatch.setattr(task_status, "redis_client", fake)
    monkeypatch.setattr(project_context, "invalidate_project", lambda project_id: None)
    monkeypatch.setattr("api.worker.invalidate_project", lambda project_id: None)
    return fake


@pytest.fixture()
def db():
    from sqlmodel import SQLModel, Session
    from database import engine

    SQLModel.metadata.drop_all(engine)
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
