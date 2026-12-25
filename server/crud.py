import os
from typing import Optional

from sqlmodel import Session, select, func
from database import SessionDep
from model import ( Chunk, Project, User, UserSettings, UserBilling, ChatMessage, UserActivity, ActivityType, Saved, ChatHistory, now)

obj_map = {
    "project": Project,
    "chunk": Chunk,
    "user": User,
    "saved": Saved,
    "settings": UserSettings,
    "billing": UserBilling,
    "activity": UserActivity,
    "chat": ChatMessage,            # was missing
    "chat_history": ChatHistory,
}
# ---------- user ----------
def get_user_by_clerk_id(session: Session, clerk_id: str):
    return session.exec(select(User).where(User.clerk_id == clerk_id)).first()


def get_user_by_email(session: Session, email: str):
    return session.exec(select(User).where(User.email == email)).first()


def create_user(session: Session, clerk_id: str, email: str, username: Optional[str] = None):
    user = User(clerk_id=clerk_id, email=email, username=username)
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def get_user(session: Session, user_id: int):
    return session.get(User, user_id)


# ---------- project ----------
def create_project(
    session: Session, title: str, json_path: str, user_id: int, cover: Optional[str] = None
) -> Project:
    project = Project(title=title, json_path=json_path, user_id=user_id, cover=cover)
    session.add(project)
    session.commit()
    session.refresh(project)
    return project


def get_project(session: Session, project_id: int):
    return session.get(Project, project_id)


def list_projects(session: Session, user_id: int):
    return session.exec(select(Project).where(Project.user_id == user_id)).all()


def update_project(session: Session, project_id: int, title: str):
    project = session.get(Project, project_id)
    if not project:
        return None
    project.title = title
    project.updated_at = now()
    session.add(project)
    session.commit()
    session.refresh(project)
    return project

def update_chunk_vid_path(session: Session, project_id: int, chunk_id: int, path: str):
    project = session.get(Project, project_id)
    chunk = session.get(Chunk, chunk_id)
    if not project and chunk:
        return None
    chunk.video_url = path
    chunk.updated_at = now()
    session.add(chunk)
    session.commit()
    session.refresh(chunk)
    return "sucessfully stored video url"


def set_video_path(session: Session, project_id: int, video_path: str):
    project = session.get(Project, project_id)
    if not project:
        return None
    project.video_path = video_path
    project.updated_at = now()
    session.add(project)
    session.commit()
    session.refresh(project)
    return project


def set_cover(session: Session, project_id: int, cover: str):
    project = session.get(Project, project_id)
    if not project:
        return None
    project.cover = cover
    project.updated_at = now()
    session.add(project)
    session.commit()
    session.refresh(project)
    return project


def delete_project(session: Session, project_id: int, remove_files: bool = True):
    project = session.get(Project, project_id)
    if not project:
        return False
    
    for message in session.exec(select(ChatMessage).where(ChatMessage.project_id == project_id)).all():
        session.delete(message)
    session.flush()  # children are removed before the project

    json_path = project.json_path
    session.delete(project)
    session.commit()

    if remove_files and json_path and os.path.exists(json_path):
        os.remove(json_path)
    return True


# ---------- chunks ----------
def insert_chunks(session: Session, project_id: int, chunks: dict) -> int:
    """
    chunks = the dict loaded from json_path:
      { "chunk_1": {"text": ..., "summarized_text": ..., "quiz": [...], "audio": ..., "project_name": ...}, ... }
    """
    # idempotency: skip if already inserted
    existing = session.exec(select(Chunk).where(Chunk.project_id == project_id)).first()
    if existing:
        return 0

    count = 0
    for idx, (key, chunk) in enumerate(chunks.items(), start=1):
        session.add(
            Chunk(
                project_id=project_id,
                index=idx,
                key=key,
                text=chunk.get("text", ""),
                summarized_text=chunk.get("summarized_text"),
                audio=chunk.get("audio"),
                podcast=chunk.get("podcast"),
                quiz=chunk.get("quiz", []),
                project_name=chunk.get("project_name"),
            )
        )
        count += 1

    session.commit()
    return count

# the video worker's names -> the database columns
WORKER_FIELDS = {
    "summary": "summarized_text",
    "audio_url": "audio",
    "video_url": "video_url",
    "podcast_url": "podcast",
    "quiz": "quiz",
}


def has_content(chunks: dict) -> bool:
    """True when the worker produced at least one result (summary, quiz, audio, video or podcast) for any chunk."""
    return any(c.get(field) for c in chunks.values() if isinstance(c, dict) for field in WORKER_FIELDS)


def _chunk_number(key: str, fallback: int) -> int:
    tail = key.rsplit("_", 1)[-1]
    return int(tail) if key.startswith("chunk_") and tail.isdigit() else fallback


def save_worker_result(session: Session, project_id: int, chunks: dict, project_name: Optional[str] = None) -> int:
    """Write what the worker sent back into the chunks table: one row per chunk, created or updated.

    chunks = {"chunk_1": {"text", "summary", "quiz", "audio_url", "video_url", "podcast_url"}, ...}
    Safe to call twice with the same data (the worker retries when it does not hear back).
    A field that is null in the payload never wipes a value that is already stored.
    Returns the number of chunks written."""
    existing = {c.key: c for c in session.exec(select(Chunk).where(Chunk.project_id == project_id)).all()}

    for position, (key, data) in enumerate(chunks.items(), start=1):
        if not isinstance(data, dict):
            continue
        row = existing.get(key)
        if row is None:
            row = Chunk(project_id=project_id, index=_chunk_number(key, position), key=key, text=data.get("text") or "")
        elif data.get("text"):
            row.text = data["text"]
        for worker_field, column in WORKER_FIELDS.items():
            value = data.get(worker_field)
            if value:
                setattr(row, column, value)
        if project_name:
            row.project_name = project_name
        session.add(row)

    session.commit()
    return len(chunks)


def get_project_chunks(session, project_id):
    return session.exec(select(Chunk).where(Chunk.project_id == project_id)).all()

def read_object(obj_name: str, session: SessionDep, limit: int = 100):
    """
    Read multiple records with rate limit
    """
    model_class = obj_map.get(obj_name.lower())
    if not model_class:
        return None
    
    data = session.exec(
        select(model_class).limit(limit)
    ).all()
    return data

def read_user_object(obj_name: str, session: SessionDep, user_id: int):
    """
    Read multiple records with rate limit
    """
    model_class = obj_map.get(obj_name.lower())
    if not model_class:
        return None
    
    data = session.exec(
        select(model_class).where(model_class.user_id == user_id)
    ).all()
    return data

def create_data(obj_name: str, data_obj, session):
    """
    Create a new record
    """
    model_class = obj_map.get(obj_name.lower())
    if not model_class:
        return False, None
    
    instance = model_class(**data_obj.dict() if hasattr(data_obj, 'dict') else data_obj)
    session.add(instance)
    session.commit()
    session.refresh(instance)
    return True, instance

def update_data(obj_name: str, obj_id: int, data_obj, session: SessionDep):
    """
    Update an existing record
    """
    model_class = obj_map.get(obj_name.lower())
    if not model_class:
        return False, None
    
    existing = session.exec(
        select(model_class).where(model_class.id == obj_id)
    ).first()
    
    if not existing:
        return False, None
    
    update_data = data_obj.dict() if hasattr(data_obj, 'dict') else data_obj
    for key, value in update_data.items():
        if value is not None and hasattr(existing, key):
            setattr(existing, key, value)
    
    session.add(existing)
    session.commit()
    session.refresh(existing)
    return True, existing

def delete_data(obj_name: str, obj_id: int, session: SessionDep):
    """
    Delete a record
    """
    model_class = obj_map.get(obj_name.lower())
    if not model_class:
        return False
    
    existing = session.exec(
        select(model_class).where(model_class.id == obj_id)
    ).first()
    
    if not existing:
        return False
    
    session.delete(existing)
    session.commit()
    return True

def get_single_data(obj_id: int, obj_name: str, session: SessionDep):
    """
    Get a single record by ID
    """
    model_class = obj_map.get(obj_name.lower())
    if not model_class:
        return None
    
    data = session.exec(
        select(model_class).where(model_class.id == obj_id)
    ).first()
    return data

def get_user_single_data(obj_id: int, obj_name: str, session: SessionDep, user_id: int):
    """
    Get a single record that belongs to the user
    """
    model_class = obj_map.get(obj_name.lower())
    if not model_class:
        return None

    statement = select(model_class).where(
        model_class.id == obj_id,
        model_class.user_id == user_id,
    )
    return session.exec(statement).first()


def delete_user_data(obj_name: str, obj_id: int, session: SessionDep, user_id: int):
    """
    Delete a record only if it belongs to the user
    """
    existing = get_user_single_data(obj_id, obj_name, session, user_id)
    if not existing:
        return False

    session.delete(existing)
    session.commit()
    return True

# ---------- user-scoped (settings / billing / activity) ----------
def get_user_settings(session: Session, user_id: int):
    return session.exec(
        select(UserSettings).where(UserSettings.user_id == user_id)
    ).first()


def get_or_create_user_settings(session: Session, user_id: int):
    settings = get_user_settings(session, user_id)
    if settings:
        return settings
    _, settings = create_data("settings", {"user_id": user_id}, session)
    return settings


def get_user_billing(session: Session, user_id: int):
    return session.exec(
        select(UserBilling).where(UserBilling.user_id == user_id)
    ).first()


def get_or_create_user_billing(session: Session, user_id: int):
    billing = get_user_billing(session, user_id)
    if billing:
        return billing
    _, billing = create_data("billing", {"user_id": user_id}, session)
    return billing


def list_user_activities(
    session: Session, user_id: int, limit: int = 50, offset: int = 0, type: Optional[str] = None
):
    stmt = select(UserActivity).where(UserActivity.user_id == user_id)
    if type:
        stmt = stmt.where(UserActivity.type == type)
    stmt = stmt.order_by(UserActivity.created_at.desc()).offset(offset).limit(limit)
    return session.exec(stmt).all()


ACTIVITY_TITLES = {
    ActivityType.VIEWED_PROJECT: "Opened a project",
    ActivityType.CREATED_PROJECT: "Created a project",
    ActivityType.PLAYED_PODCAST: "Listened to a podcast",
    ActivityType.PLAYED_AUDIO: "Listened to audio",
    ActivityType.WATCHED_VIDEO: "Watched a video",
    ActivityType.TOOK_QUIZ: "Took a quiz",
    ActivityType.OTHER: "Activity",
}


def log_activity(
    session: Session,
    user_id: int,
    type: ActivityType = ActivityType.OTHER,
    project_id: Optional[int] = None,
    data: Optional[dict] = None,
    action: Optional[str] = None,
    status: str = "completed",
):
    """Call from any endpoint/task, e.g.
    log_activity(session, uid, ActivityType.TOOK_QUIZ, project_id=3, data={"score": 4, "total": 5})
    """
    type = ActivityType(type)

    # "viewed project" is a "last viewed" list: keep one row per project, moved to the top.
    if type == ActivityType.VIEWED_PROJECT and project_id is not None:
        old = session.exec(
            select(UserActivity).where(
                UserActivity.user_id == user_id,
                UserActivity.type == type.value,
                UserActivity.project_id == project_id,
            )
        ).all()
        for row in old:
            session.delete(row)

    activity = UserActivity(
        user_id=user_id,
        type=type.value,
        project_id=project_id,
        action=action or ACTIVITY_TITLES[type],
        data=data or {},
        status=status,
    )
    session.add(activity)
    session.commit()
    session.refresh(activity)
    return activity

# ---------- chat ----------
def get_chunk_by_index(session: Session, project_id: int, index: int):
    return session.exec(
        select(Chunk).where(Chunk.project_id == project_id, Chunk.index == index)
    ).first()
    
def get_all_chunk(session: Session, project_id: int):
    return session.exec(
        select(Chunk).where(Chunk.project_id == project_id)
    ).first()

def count_project_chunks(session: Session, project_id: int) -> int:
    """Cheap indexed COUNT, used to tell whether the Redis copy of a project is complete."""
    return session.exec(
        select(func.count()).select_from(Chunk).where(Chunk.project_id == project_id)
    ).one()

def list_chat_messages(session: Session, user_id: int, project_id: Optional[int] = None,
                       chunk_index: Optional[int] = None, limit: int = 50):
    """The latest messages for one page (or the general chat), oldest first."""
    rows = session.exec(
        select(ChatMessage)
        .where(
            ChatMessage.user_id == user_id,
            ChatMessage.project_id == project_id,
            ChatMessage.chunk_index == chunk_index,
        )
        .order_by(ChatMessage.id.desc())
        .limit(limit)
    ).all()
    return list(reversed(rows))

    
# ---------- chat history (a ChatHistory holds many ChatMessage rows) ----------
def list_chat_histories(session: Session, user_id: int):
    """The user's chats, most recently active first."""
    return session.exec(
        select(ChatHistory)
        .where(ChatHistory.user_id == user_id)
        .order_by(ChatHistory.updated_at.desc())
    ).all()


def list_chat_thread(session: Session, user_id: int, chat_id: int, limit: Optional[int] = None):
    """Messages of one chat, oldest first. With `limit`, only the latest N."""
    stmt = select(ChatMessage).where(
        ChatMessage.user_id == user_id, ChatMessage.chat_id == chat_id
    )
    if limit is None:
        return session.exec(stmt.order_by(ChatMessage.id.asc())).all()
    rows = session.exec(stmt.order_by(ChatMessage.id.desc()).limit(limit)).all()
    return list(reversed(rows))


def touch_chat_history(session: Session, chat_id: int):
    """Move a chat to the top of the list after a new message."""
    return update_data("chat_history", chat_id, {"updated_at": now()}, session)


def delete_chat_history(session: Session, user_id: int, chat_id: int) -> bool:
    """Delete a chat and its messages, only if it belongs to the user."""
    chat = get_user_single_data(chat_id, "chat_history", session, user_id)
    if not chat:
        return False
    for message in session.exec(select(ChatMessage).where(ChatMessage.chat_id == chat_id)).all():
        session.delete(message)
    session.flush()  # messages go before the chat row they point to
    session.delete(chat)
    session.commit()
    return True