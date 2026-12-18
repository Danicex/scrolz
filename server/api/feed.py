from fastapi import APIRouter
from sqlmodel import func, select

from authentication.auth import CurrentUser
from database import SessionDep
from model import Chunk, Project, User
from redis_client import redis_client
from utils.r2_urls import r2_url

router = APIRouter(prefix="/feed", tags=["feed"])


def video_query():
    return (
        select(Chunk, Project, User)
        .join(Project, Chunk.project_id == Project.id)
        .join(User, Project.user_id == User.id)
        .where(Chunk.video_url.is_not(None))
    )


def to_items(rows):
    return [
        {
            "id": c.id,
            "title": p.title,
            "video_url": r2_url(c.video_url),
            "user_name": u.username,
            "thumbnail": r2_url(p.cover),
        }
        for c, p, u in rows
    ]


SEEN_TTL = 60 * 60 * 24  # forget what a user has seen after a day

@router.get("/shuffle")
def render_feed(session: SessionDep, user_id: CurrentUser):
    key = f"feed:seen:{user_id}"
    seen = [int(i) for i in redis_client.smembers(key)]

    base = video_query().order_by(func.random()).limit(10)
    rows = session.exec(base.where(Chunk.id.not_in(seen)) if seen else base).all()

    # user has seen everything: start over instead of returning an empty feed
    if not rows and seen:
        redis_client.delete(key)
        rows = session.exec(base).all()

    if rows:
        redis_client.sadd(key, *[c.id for c, _, _ in rows])
        redis_client.expire(key, SEEN_TTL)
    return {"items": to_items(rows)}


@router.get("/user_feed/{shuffle}")
def render_user_feed(shuffle: bool, session: SessionDep, user_id: CurrentUser):
    order = func.random() if shuffle else Chunk.id
    rows = session.exec(video_query().where(Project.user_id == user_id).order_by(order)).all()
    return {"items": to_items(rows)}