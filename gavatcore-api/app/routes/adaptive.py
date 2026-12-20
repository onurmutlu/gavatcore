"""Opt-in SaaS integration. Tenant namespace is the authenticated account ID."""
import os
import sqlite3
from pathlib import Path
from fastapi import Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.dependencies import get_current_user, get_db
from app.models.bot_instance import BotInstance
from apis.adaptive_persona_api import build_router
from character_engine.adaptive_admin import AdaptiveAdmin
from character_engine.adaptive_persona import RuleStore
from character_engine.adaptive_memory import MemoryStore

def authorize(actor, scope, action):
    return getattr(actor, "id", None) is not None and str(actor.id) == scope.tenant and action in {"read", "review", "forget"}

def get_admin():
    path = Path(os.environ["ADAPTIVE_DB_PATH"])
    if not path.is_absolute():
        raise RuntimeError("ADAPTIVE_DB_PATH must be absolute")
    db = sqlite3.connect(str(path), timeout=5, check_same_thread=False)
    try:
        yield AdaptiveAdmin(RuleStore(db), MemoryStore(db), authorize)
    finally:
        db.close()

async def get_scoped_actor(tenant: str, persona: str,
                           actor=Depends(get_current_user),
                           db: AsyncSession=Depends(get_db)):
    # Persona namespace is the canonical decimal bot instance ID.
    if str(actor.id) != tenant:
        raise HTTPException(403, "Access denied")
    try:
        bot_id = int(persona)
        if not 0 < bot_id <= 2147483647 or str(bot_id) != persona:
            raise ValueError()
    except ValueError:
        raise HTTPException(404, "Bot not found")
    result = await db.execute(select(BotInstance.id).where(
        BotInstance.id == bot_id, BotInstance.user_id == actor.id))
    if result.scalar_one_or_none() is None:
        raise HTTPException(404, "Bot not found")
    return actor

router = build_router(get_scoped_actor, get_admin)

from character_engine.adaptive_dataset_admin import DatasetAdmin
from character_engine.adaptive_persona import Scope
from pydantic import BaseModel, StrictBool

def get_dataset_admin():
    path = Path(os.environ["ADAPTIVE_DB_PATH"])
    if not path.is_absolute():
        raise RuntimeError("ADAPTIVE_DB_PATH must be absolute")
    db = sqlite3.connect(str(path), timeout=5, check_same_thread=False)
    try:
        yield DatasetAdmin(db, lambda actor, scope, action:
            str(actor.id) == scope.tenant and action in {"dataset_read","dataset_review"})
    finally:
        db.close()

class DatasetReview(BaseModel):
    approve: StrictBool
    privacy_reviewed: StrictBool = False

@router.get("/{tenant}/{persona}/dataset")
def dataset_list(tenant: str, persona: str, actor=Depends(get_scoped_actor), admin=Depends(get_dataset_admin)):
    return admin.list(actor, Scope(tenant,persona))

@router.get("/{tenant}/{persona}/dataset/metrics")
def dataset_metrics(tenant: str, persona: str, actor=Depends(get_scoped_actor), admin=Depends(get_dataset_admin)):
    return admin.metrics(actor, Scope(tenant,persona))

@router.patch("/{tenant}/{persona}/dataset/{candidate_id}")
def dataset_review(tenant: str, persona: str, candidate_id: int, body: DatasetReview,
                   actor=Depends(get_scoped_actor), admin=Depends(get_dataset_admin)):
    try:
        admin.review(actor, Scope(tenant,persona), candidate_id,
                     approve=body.approve, privacy_reviewed=body.privacy_reviewed)
    except PermissionError:
        raise HTTPException(403, "Review not authorized")
    except LookupError:
        raise HTTPException(404, "Candidate not found")
    return {"ok":True}
