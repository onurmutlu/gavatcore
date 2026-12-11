"""Authenticated, explicitly provisioned pilot operator only."""
import asyncio
import hmac
import os
from datetime import datetime
from uuid import UUID
from typing import Literal
from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field, StrictInt
from app.core.dependencies import get_current_user
from app.core.config import settings
from app.services.paid_media import configured_queue, check_channel, CHANNEL, MAX_UPLOAD

router = APIRouter()

def operator(user=Depends(get_current_user), x_paid_media_key: str = Header(default="")):
    key = os.getenv("PAID_MEDIA_OPERATOR_KEY", "")
    owner = os.getenv("PAID_MEDIA_OWNER_ID", "")
    if settings.PANEL_LOCAL_PREVIEW or len(key) < 32 or not owner.isdecimal() or str(user.id) != owner or not hmac.compare_digest(key.encode(), x_paid_media_key.encode()):
        raise HTTPException(403, "Paid Media pilot operator not authorized")
    return user.id

class Media(BaseModel):
    type: Literal["photo", "video"]
    media: str = Field(min_length=10, max_length=512)

class Post(BaseModel):
    stars: StrictInt = Field(ge=1, le=25000)
    media: list[Media] = Field(min_length=1, max_length=10)
    caption: str = Field(default="", max_length=1024)
    due: datetime
    confirm: Literal[True]
    request_id: UUID

class Approval(BaseModel):
    due: datetime
    confirm: Literal[True]

@router.get("/channel")
async def channel(owner=Depends(operator)):
    try:
        await asyncio.to_thread(check_channel)
    except Exception:
        raise HTTPException(409, "Channel identity or posting permission could not be verified")
    return {"channel": CHANNEL, "verified": True, "live_enabled": live_enabled()}

def live_enabled():
    return os.getenv("PAID_MEDIA_LIVE") == "1" and not settings.PANEL_LOCAL_PREVIEW

# Single bounded upload per process; storage quota is enforced transactionally.
upload_slot = asyncio.Semaphore(1)

@router.post("/library", status_code=201)
async def upload(request: Request, owner=Depends(operator)):
    if upload_slot.locked():
        raise HTTPException(429, "Another upload is in progress")
    async with upload_slot:
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > MAX_UPLOAD:
                raise HTTPException(413, "Maximum upload size is 20 MiB")
            data.extend(chunk)
        try:
            return await asyncio.to_thread(configured_queue().upload, owner, bytes(data))
        except ValueError as exc:
            raise HTTPException(422, str(exc))

@router.get("/library")
def library(owner=Depends(operator)):
    return configured_queue().library(owner)

@router.get("/library/{id}")
def preview(id: str, owner=Depends(operator)):
    from contextlib import closing
    with closing(configured_queue().connect()) as db:
        row = db.execute("SELECT data,mime FROM paid_uploads WHERE id=? AND owner=?", (id, owner)).fetchone()
        if not row:
            raise HTTPException(404, "Media unavailable")
        return Response(row["data"], media_type=row["mime"], headers={"Cache-Control":"no-store", "X-Content-Type-Options":"nosniff"})

@router.delete("/library/{id}")
def delete_upload(id: str, owner=Depends(operator)):
    if not configured_queue().delete_upload(owner, id):
        raise HTTPException(409, "Media unavailable or used by pending posts")
    return {"deleted": True}

@router.get("/status")
def state(owner=Depends(operator)):
    return {"channel": CHANNEL, "live_enabled": live_enabled()}

@router.get("/posts")
def history(owner=Depends(operator)):
    return configured_queue().history(owner)

@router.post("/posts", status_code=201)
def create(post: Post, owner=Depends(operator)):
    if post.due.tzinfo is None:
        raise HTTPException(422, "Timezone required")
    try:
        queue = configured_queue()
        id = queue.create(owner, post.stars, [m.model_dump() for m in post.media], post.caption, post.due.timestamp(), draft=True, request_id=str(post.request_id))
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    return {"id": id, "status": queue.get_status(owner,id)}

@router.post("/posts/{id}/approve")
async def approve(id: str, post: Approval, owner=Depends(operator)):
    if not live_enabled():
        raise HTTPException(409, "Live publishing disabled; draft retained")
    if post.due.tzinfo is None:
        raise HTTPException(422, "Timezone required")
    try:
        await asyncio.to_thread(check_channel)
    except Exception:
        raise HTTPException(409, "Channel permission not verified")
    try:
        approved = await asyncio.to_thread(configured_queue().approve, owner, id, post.due.timestamp())
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    if not approved:
        raise HTTPException(409, "Draft not available")
    return {"status": "scheduled"}

@router.delete("/posts/{id}")
def cancel(id: str, owner=Depends(operator)):
    if not configured_queue().cancel(owner, id):
        raise HTTPException(409, "Post not cancellable")
    return {"status": "cancelled"}

async def worker():
    while True:
        if live_enabled() and os.getenv("PAID_MEDIA_OWNER_ID", "").isdecimal():
            try:
                await asyncio.to_thread(configured_queue().run_one, int(os.environ["PAID_MEDIA_OWNER_ID"]), enabled=True)
            except Exception:
                # No credential or media logging. Pending records remain durable.
                import logging
                logging.getLogger(__name__).error("Paid media scheduler failed")
        await asyncio.sleep(5)
