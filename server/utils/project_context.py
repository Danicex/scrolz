"""Project text for the AI chat: cached in Redis, and only the relevant parts go to the model.

Why not send the whole project every time?
  - a long PDF is far bigger than what you want to pay for on every message
  - a very long prompt makes answers slower and usually less accurate
So the flow is:
  1. the first chat about a project copies its chunks from the database into Redis
     (one HASH per project: field = part number, value = the text)
  2. every message reads that HASH (no database load) and picks the few parts that
     best match the question (BM25 keyword ranking, no extra service needed)
  3. only those parts, labelled "[Part N]", go into the prompt
A short project (under MAX_CONTEXT_CHARS) is sent whole, in reading order.
"""
import logging
import math
import re
from collections import Counter
from typing import Dict, List, Optional

import redis

import crud
from redis_client import redis_client

log = logging.getLogger(__name__)

CACHE_TTL = 30 * 60          # seconds; every read pushes it forward again
MAX_CONTEXT_CHARS = 16000    # about 4,000 tokens of study material per question
MAX_PARTS = 8                # never send more than this many parts
MIN_ROOM = 400               # don't squeeze in a part if less than this many chars are left
COUNT_FIELD = "_n"           # how many chunks the database had when this copy was made

_WORD = re.compile(r"[a-z0-9]+")
_STOP = frozenset(
    "a an and are as at be by for from how i in is it of on or that the this to was "
    "what when where which who why with you your can do does did me my we about explain "
    "tell please give".split()
)


def _key(project_id: int) -> str:
    return f"chat:project:{project_id}:chunks"


def invalidate_project(project_id: int) -> None:
    """Call when a project's text changes or the project is deleted."""
    try:
        redis_client.delete(_key(project_id))
    except redis.RedisError:
        log.warning("Could not clear the chat cache for project %s", project_id)


def load_project_chunks(session, project_id: int) -> Dict[int, str]:
    """{part number: text}. Redis first; the database only when Redis has no complete copy."""
    key = _key(project_id)
    try:
        cached = redis_client.hgetall(key)
        if cached:
            stored = int(cached.get(COUNT_FIELD, -1))
            if stored == crud.count_project_chunks(session, project_id):
                redis_client.expire(key, CACHE_TTL)
                return {int(k): v for k, v in cached.items() if k != COUNT_FIELD}
            # a different number of chunks than before (still being processed?): rebuild
    except (redis.RedisError, ValueError):
        log.warning("Redis read failed for project %s, using the database", project_id)

    chunks = {c.index: c.text for c in crud.get_project_chunks(session, project_id) if c.text}
    try:
        pipe = redis_client.pipeline()
        pipe.delete(key)
        if chunks:
            pipe.hset(key, mapping={**{str(i): t for i, t in chunks.items()},
                                    COUNT_FIELD: len(chunks)})
            pipe.expire(key, CACHE_TTL)
        pipe.execute()
    except redis.RedisError:
        log.warning("Redis write failed for project %s", project_id)
    return chunks


# ---------------------------------------------------------------- ranking
def _tokens(text: str) -> List[str]:
    return [w for w in _WORD.findall(text.lower()) if len(w) > 1 and w not in _STOP]


def rank_parts(chunks: Dict[int, str], query: str) -> List[int]:
    """Part numbers that match the query, best first (BM25). Parts with no match are left out."""
    terms = set(_tokens(query))
    if not terms or not chunks:
        return []

    counts = {i: Counter(_tokens(t)) for i, t in chunks.items()}
    lengths = {i: sum(c.values()) for i, c in counts.items()}
    avg = (sum(lengths.values()) / len(lengths)) or 1.0
    n = len(counts)
    df = {t: sum(1 for c in counts.values() if t in c) for t in terms}

    k1, b = 1.5, 0.75
    scores = {}
    for i, c in counts.items():
        s = 0.0
        for t in terms:
            f = c.get(t, 0)
            if not f:
                continue
            idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
            s += idf * f * (k1 + 1) / (f + k1 * (1 - b + b * lengths[i] / avg))
        if s > 0:
            scores[i] = s
    return sorted(scores, key=scores.get, reverse=True)


def pick_parts(chunks: Dict[int, str], query: str, pinned: Optional[int] = None) -> List[int]:
    """Which parts to send, in reading order."""
    if sum(len(t) for t in chunks.values()) <= MAX_CONTEXT_CHARS:
        return sorted(chunks)  # small project: send all of it

    order = [pinned] if pinned in chunks else []
    order += [i for i in rank_parts(chunks, query) if i != pinned]
    if not order:  # nothing matched (e.g. "summarise this"): start of the document
        order = sorted(chunks)

    chosen, used = [], 0
    for i in order:
        if len(chosen) >= MAX_PARTS or MAX_CONTEXT_CHARS - used < MIN_ROOM:
            break
        used += min(len(chunks[i]), MAX_CONTEXT_CHARS - used)
        chosen.append(i)
    return sorted(chosen)


def build_material(chunks: Dict[int, str], query: str, pinned: Optional[int] = None) -> str:
    """The text block that goes into the prompt."""
    used, blocks = 0, []
    for i in pick_parts(chunks, query, pinned):
        text = chunks[i][: MAX_CONTEXT_CHARS - used]
        used += len(text)
        blocks.append(f"[Part {i}]\n{text}")
    return "\n\n".join(blocks)