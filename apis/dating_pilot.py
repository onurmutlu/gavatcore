"""Closed dating pilot. Disabled by default; separate signed Telegram login."""
import hashlib
import hmac
import os
import sqlite3
from pathlib import Path
from typing import List, Callable, Optional
from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field, StrictBool, StrictInt
from tools.dating_copilot import DatingStore, Profile


class Registration(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    age: StrictInt
    gender: str
    seeking: List[str]
    min_age: StrictInt = 18
    max_age: StrictInt = 49
    languages: List[str] = Field(default_factory=list)
    country: str = Field(default="", max_length=60)
    interests: List[str] = Field(default_factory=list)
    opt_in: StrictBool
    adult_confirmed: StrictBool
    noncommercial: StrictBool


class Target(BaseModel):
    id: str = Field(min_length=32, max_length=32)


def create_dating_router(verify: Callable, bot_token: str, data_dir: Path):
    router = APIRouter(prefix="/api/dating", tags=["Closed dating pilot"])

    def approved_ids():
        return {item.strip() for item in os.getenv("DATING_PILOT_REVIEWED_ADULT_IDS", "").split(",") if item.strip()}

    def token_for(user_id):
        return hmac.new(os.environ["DATING_PILOT_SECRET"].encode(), str(user_id).encode(), hashlib.sha256).hexdigest()

    def visible_hashes():
        return {hashlib.sha256(token_for(i).encode()).hexdigest() for i in approved_ids()}

    def identity(x_telegram_init_data: Optional[str] = Header(None)):
        secret = os.getenv("DATING_PILOT_SECRET", "")
        if os.getenv("DATING_PILOT_ENABLED") != "1" or len(secret) < 32 or not bot_token:
            raise HTTPException(503, "Tanışma pilotu henüz açılmadı.")
        if not x_telegram_init_data or len(x_telegram_init_data) > 16384:
            raise HTTPException(401, "Telegram MiniApp içinden açın.")
        user = verify(x_telegram_init_data, bot_token)
        if not isinstance(user, dict) or type(user.get("id")) is not int:
            raise HTTPException(401, "Geçersiz Telegram oturumu.")
        # Operators must separately review adult eligibility before allowlisting.
        if str(user["id"]) not in approved_ids():
            raise HTTPException(403, "Kapalı pilot: yetişkin uygunluk kontrolü gerekli.")
        return token_for(user["id"])

    def store():
        data_dir.mkdir(parents=True, exist_ok=True)
        s = DatingStore(str(data_dir / "dating_pilot.sqlite3"))
        try:
            yield s
        finally:
            s.close()

    @router.get("/me")
    def me(actor: str = Depends(identity), db: DatingStore = Depends(store)):
        try:
            db._actor(actor)
        except PermissionError:
            return {"registered": False}
        return {"registered": True}

    @router.post("/register", status_code=201)
    def register(payload: Registration, actor: str = Depends(identity), db: DatingStore = Depends(store)):
        p = Profile(payload.name, payload.age, payload.gender, tuple(payload.seeking),
                    payload.min_age, payload.max_age, tuple(payload.languages), payload.country,
                    tuple(payload.interests), payload.noncommercial)
        try:
            db.register(p, opt_in=payload.opt_in, adult_confirmed=payload.adult_confirmed, server_token=actor)
        except sqlite3.IntegrityError:
            raise HTTPException(409, "Profil zaten kayıtlı.")
        except ValueError:
            raise HTTPException(422, "Profil şartlarını kontrol edin.")
        return {"registered": True}

    @router.get("/discover")
    def discover(actor: str = Depends(identity), db: DatingStore = Depends(store)):
        try:
            return {"profiles": db.discover(actor, visible_token_hashes=visible_hashes())}
        except PermissionError:
            raise HTTPException(403, "Önce profil oluşturun.")

    @router.post("/like")
    def like(payload: Target, actor: str = Depends(identity), db: DatingStore = Depends(store)):
        try:
            row = db.db.execute("SELECT token_hash FROM profiles WHERE id=?", (payload.id,)).fetchone()
            if row is None or row[0] not in visible_hashes():
                raise ValueError("Unavailable profile")
            return {"matched": db.like(actor,payload.id)}
        except (PermissionError, ValueError):
            raise HTTPException(404, "Profil kullanılamıyor.")

    @router.post("/block")
    def block(payload: Target, actor: str = Depends(identity), db: DatingStore = Depends(store)):
        try:
            db.block(actor, payload.id)
        except (PermissionError, ValueError):
            raise HTTPException(404, "Profil kullanılamıyor.")
        return {"ok": True}

    @router.delete("/me")
    def withdraw(actor: str = Depends(identity), db: DatingStore = Depends(store)):
        try:
            db.withdraw(actor)
        except PermissionError:
            pass
        return {"registered": False}

    return router
