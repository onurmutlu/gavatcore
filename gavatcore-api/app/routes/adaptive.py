"""Opt-in SaaS integration. Tenant namespace is the authenticated account ID."""
import os
import sqlite3
from pathlib import Path
from app.core.dependencies import get_current_user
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

router = build_router(get_current_user, get_admin)
