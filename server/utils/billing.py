"""Token wallet: the only code that talks to RevenueCat with the secret key."""

import asyncio
import hashlib
import hmac
import os
import json
import time

import httpx
from fastapi import APIRouter, HTTPException

from authentication.auth import CurrentUser
from redis_client import redis_client

SECRET_KEY = os.environ["REVENUECAT_SECRET_KEY"]  # v2 secret key (sk_...)
PROJECT_ID = os.environ["REVENUECAT_PROJECT_ID"]
ID_SECRET = os.environ["APP_USER_ID_SECRET"]  # long random string, never change it
CURRENCY = "TOKEN"

# tokens per 500-word chunk, one price per action
PRICES = {
    action: int(os.environ[f"{action.upper()}_TOKEN"])
    for action in ("tts", "summary", "quiz", "podcast", "video")
}

router = APIRouter(prefix="/billing", tags=["billing"])


def app_user_id(user_id) -> str:
    """Stable, hard to guess RevenueCat customer ID for one of your users."""
    return hmac.new(ID_SECRET.encode(), str(user_id).encode(), hashlib.sha256).hexdigest()


async def _request(method: str, user_id, suffix: str = "", **kwargs) -> httpx.Response:
    url = (
        f"https://api.revenuecat.com/v2/projects/{PROJECT_ID}"
        f"/customers/{app_user_id(user_id)}/virtual_currencies{suffix}"
    )
    headers = {"Authorization": f"Bearer {SECRET_KEY}", **kwargs.pop("headers", {})}

    async with httpx.AsyncClient(timeout=15) as client:
        for attempt in range(3):
            try:
                response = await client.request(method, url, headers=headers, **kwargs)
                if response.status_code != 429 and response.status_code < 500:
                    return response
            except httpx.TransportError:
                pass
            if attempt < 2:
                await asyncio.sleep(2**attempt)

    raise HTTPException(503, "Billing service unavailable, try again")


async def get_balance(user_id) -> int:
    response = await _request("GET", user_id)
    if response.status_code == 404:  # RevenueCat has not seen this user yet
        return 0
    if response.is_error:
        raise HTTPException(502, "Could not read token balance")
    for item in response.json()["items"]:
        if item["currency_code"] == CURRENCY:
            return item["balance"]
    return 0


async def charge(user_id, cost: int, job_id: str) -> None:
    """Take tokens for a job. Repeating the same job_id never charges twice."""
    # saved first, so the worker can refund even if our reply gets lost
    redis_client.set(
        f"charge:{job_id}",
        json.dumps({"user_id": user_id, "cost": cost}),
        ex=7 * 24 * 3600,
    )
    response = await _request(
        "POST",
        user_id,
        "/transactions",
        json={"adjustments": {CURRENCY: -cost}},
        headers={"Idempotency-Key": f"spend:{job_id}"},
    )
    if response.status_code in (404, 422):
        redis_client.delete(f"charge:{job_id}")
        raise HTTPException(402, "Not enough tokens")
    if response.is_error:
        raise HTTPException(502, "Token update failed")


def refund_job(job_id: str) -> None:
    """Give the tokens back. Plain (sync) function, so Celery tasks can call it.

    Safe to call more than once for the same job.
    """
    raw = redis_client.get(f"charge:{job_id}")
    if not raw:
        return
    record = json.loads(raw)
    url = (
        f"https://api.revenuecat.com/v2/projects/{PROJECT_ID}"
        f"/customers/{app_user_id(record['user_id'])}/virtual_currencies/transactions"
    )
    headers = {
        "Authorization": f"Bearer {SECRET_KEY}",
        "Idempotency-Key": f"refund:{job_id}",
    }
    for attempt in range(3):
        try:
            response = httpx.post(
                url,
                json={"adjustments": {CURRENCY: record["cost"]}},
                headers=headers,
                timeout=15,
            )
            response.raise_for_status()
            redis_client.delete(f"charge:{job_id}")
            return
        except httpx.HTTPError:
            if attempt == 2:
                raise  # the record stays in Redis, so you can retry later
            time.sleep(2**attempt)


@router.get("/me")
async def my_wallet(user_id: CurrentUser):
    return {
        "app_user_id": app_user_id(user_id),
        "balance": await get_balance(user_id),
    }