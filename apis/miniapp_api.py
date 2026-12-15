#!/usr/bin/env python3
"""
🚀 GAVATCore Multi-Tenant Telegram MiniApp API
FastAPI backend providing:
- Telegram WebApp initData HMAC-SHA256 authentication
- Userbot Telethon phone onboarding flow (send-code, verify-code, verify-2fa)
- Automatic Telegram group discovery & broadcast message template management
- DM auto-responder & character engine configuration
- Telegram Stars (XTR) payment invoices and license activation
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import os
import re
import sqlite3
import time
import unicodedata
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Literal, Optional
from urllib.parse import parse_qsl, unquote, urlparse

import httpx
import jwt
from dotenv import load_dotenv
from fastapi import (
    Depends,
    FastAPI,
    File,
    Form,
    Header,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from telethon import TelegramClient
from telethon.errors import (
    PasswordHashInvalidError,
    PhoneCodeExpiredError,
    PhoneCodeInvalidError,
    PhoneNumberInvalidError,
    SessionPasswordNeededError,
)
from telethon.sessions import StringSession

from core.baron_message_bank import MessageBankConflict, read_message_bank, save_message_bank
from core.data_paths import DATA_DIR
from core.growth_campaign import GrowthCampaign
from core.product_catalog import STARS_PRICING, public_catalog
from core.tenant_models import MAX_ADMIN_CREDIT_GRANT, TenantDatabase
from services.telegram.asil_baron.panel_state import (
    read_group_catalog,
    read_panel_settings,
    update_panel_settings,
)
from services.telegram.baron_campaign import DB as BARON_CAMPAIGN_DB
from services.telegram.baron_campaign import PERSONA as BARON_PERSONA
from services.telegram.baron_campaign import load_config as load_baron_campaign

load_dotenv()

logger = logging.getLogger("gavatcore.miniapp")
logging.basicConfig(level=logging.INFO)
# httpx request logs include the full Telegram Bot API URL, which contains the
# bot token. Keep transport diagnostics without persisting credential-bearing URLs.
logging.getLogger("httpx").setLevel(logging.WARNING)

# ---------------- CONFIGURATION ---------------- #
API_ID = int(os.getenv("TELEGRAM_API_ID", "0"))
API_HASH = os.getenv("TELEGRAM_API_HASH", "")
BOT_TOKEN = os.getenv("ADMIN_BOT_TOKEN") or os.getenv("BOT_TOKEN", "")
JWT_SECRET = os.getenv("JWT_SECRET", "")
JWT_ALGORITHM = "HS256"


def _bounded_env_int(name: str, default: int, minimum: int, maximum: int) -> int:
    try:
        return max(minimum, min(maximum, int(os.getenv(name, str(default)))))
    except (TypeError, ValueError):
        return default


BARON_MIN_INTERVAL_MINUTES = 6
BARON_MAX_INTERVAL_MINUTES = 10080
BARON_DEFAULT_INTERVAL_MINUTES = _bounded_env_int(
    "BARON_DEFAULT_BROADCAST_INTERVAL_MINUTES",
    8,
    BARON_MIN_INTERVAL_MINUTES,
    BARON_MAX_INTERVAL_MINUTES,
)

app = FastAPI(
    title="GavatCore MiniApp API",
    description="Multi-tenant Telegram MiniApp API for GavatCore Bot Management Platform",
    version="3.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def add_no_cache_headers(request: Request, call_next: Any) -> Response:
    response: Response = await call_next(request)
    if request.url.path.startswith(("/miniapp", "/api/dating")) or request.url.path == "/":
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    return response


db = TenantDatabase()

try:
    from core.behavioral_psychological_engine import AdvancedBehavioralPsychologicalEngine

    behavioral_engine = AdvancedBehavioralPsychologicalEngine()
    from apis.behavioral_analytics_api import behavioral_router

    if behavioral_router:
        app.include_router(behavioral_router, tags=["Behavioral Analytics"])
except Exception as _b_init_err:
    logger.warning("Behavioral Engine initialization in miniapp_api warning: %s", _b_init_err)
    behavioral_engine = None

# In-memory storage for active onboarding sessions
# session_id -> {client, phone, phone_code_hash, bot_name, tenant_id, created_at}
active_onboarding_sessions: Dict[str, Dict[str, Any]] = {}


def _audit_route(method: str, path: str) -> Dict[str, str]:
    """Classify management requests without reading or retaining request bodies."""
    rules = (
        ("/admin/licenses", "billing", "Yönetici lisans işlemi"),
        ("/admin/leads", "lead", "Şovcu lead işlemi"),
        ("/billing/", "billing", "Ödeme veya lisans işlemi"),
        ("/ready-messages", "template", "Hazır yayın mesajı işlemi"),
        ("/admin/baron/messages", "campaign", "Baron mesaj bankası işlemi"),
        ("/admin/baron", "campaign", "Baron kampanya ayarı"),
        ("/dm-settings", "dm", "DM ve AI ayarı"),
        ("/broadcasts", "broadcast", "Toplu yayın işlemi"),
        ("/templates", "template", "Yayın şablonu işlemi"),
        ("/groups", "group", "Grup ayarı"),
        ("/automation", "bot", "Bot otomasyon işlemi"),
        ("/bots/", "bot", "Bot yönetim işlemi"),
        ("/team", "team", "Ekip ve rol işlemi"),
        ("/workspaces", "workspace", "Çalışma alanı işlemi"),
    )
    category, label = "api", "Yönetim API işlemi"
    for fragment, candidate, candidate_label in rules:
        if fragment in path:
            category, label = candidate, candidate_label
            break
    verb = {"POST": "changed", "PUT": "updated", "PATCH": "updated", "DELETE": "deleted"}.get(
        method, "requested"
    )
    return {"category": category, "action": f"{category}.{verb}", "label": label}


@app.middleware("http")
async def tenant_audit_middleware(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """Append authenticated mutations and failed requests to the tenant audit trail."""
    started = time.monotonic()
    response_status = 500
    try:
        response = await call_next(request)
        response_status = response.status_code
        return response
    finally:
        method = request.method.upper()
        path = request.url.path
        should_audit = path.startswith("/api/") and (
            method in {"POST", "PUT", "PATCH", "DELETE"} or response_status >= 400
        )
        authorization = request.headers.get("authorization", "")
        if should_audit and authorization.startswith("Bearer ") and JWT_SECRET:
            try:
                payload = jwt.decode(
                    authorization.split(" ", 1)[1], JWT_SECRET, algorithms=[JWT_ALGORITHM]
                )
                tenant_id = int(payload["tenant_id"])
                telegram_id = int(payload["telegram_id"])
                role = await db.get_membership(tenant_id, telegram_id)
                if role:
                    route = _audit_route(method, path)
                    outcome = "success" if response_status < 400 else "failed"
                    remote = request.client.host if request.client else ""
                    fingerprint_source = f"{remote}|{request.headers.get('user-agent', '')[:300]}"
                    fingerprint = hmac.new(
                        JWT_SECRET.encode(), fingerprint_source.encode(), hashlib.sha256
                    ).hexdigest()[:16]
                    numeric_parts = [part for part in path.split("/") if part.lstrip("-").isdigit()]
                    await db.record_audit_event(
                        tenant_id=tenant_id,
                        category=route["category"],
                        action=route["action"],
                        summary=f"{route['label']}: {method} {path}",
                        actor_telegram_id=telegram_id,
                        actor_role=role,
                        target_type=route["category"],
                        target_id=numeric_parts[-1] if numeric_parts else None,
                        outcome=outcome,
                        metadata={
                            "method": method,
                            "path": path,
                            "status_code": response_status,
                            "duration_ms": round((time.monotonic() - started) * 1000),
                            "query_fields": sorted(request.query_params.keys()),
                            "client_fingerprint": fingerprint,
                        },
                    )
            except Exception:
                logger.exception("Tenant audit event could not be recorded")


@app.on_event("startup")
async def on_startup() -> None:
    await db.initialize()
    logger.info("🚀 GavatCore MiniApp API started successfully.")


# ---------------- AUTH & SECURITY ---------------- #


def verify_telegram_init_data(init_data: str, bot_token: str) -> Optional[Dict[str, Any]]:
    """
    Validate Telegram WebApp initData using HMAC-SHA256
    https://core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app
    """
    try:
        parsed_data = dict(parse_qsl(init_data, keep_blank_values=True))
        received_hash = parsed_data.pop("hash", None)
        if not received_hash:
            return None

        # Build data check string: sorted alphabetically, key=value joined by \n
        data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(parsed_data.items()))

        # Secret key: HMAC-SHA256 of bot_token using "WebAppData"
        secret_key = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()

        # Calculated hash
        calculated_hash = hmac.new(
            secret_key, data_check_string.encode(), hashlib.sha256
        ).hexdigest()

        if not hmac.compare_digest(calculated_hash, received_hash):
            return None
        try:
            auth_date = int(parsed_data.get("auth_date", "0"))
        except ValueError:
            return None
        if auth_date <= 0 or abs(time.time() - auth_date) > 86400:
            return None

        user_data = parsed_data.get("user")
        if user_data:
            data = json.loads(unquote(user_data))
            if isinstance(data, dict):
                return data
        return None
    except Exception as e:
        logger.error(f"initData verification error: {e}")
        return None


def create_tenant_jwt(tenant_id: int, telegram_id: int, role: str) -> str:
    """Generate JWT auth token for tenant"""
    payload = {
        "tenant_id": tenant_id,
        "telegram_id": telegram_id,
        "role": role,
        "exp": datetime.utcnow() + timedelta(days=14),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def telegram_photo_url(user_data: Dict[str, Any]) -> Optional[str]:
    """Only retain Telegram-hosted HTTPS profile photos from verified login data."""
    value = user_data.get("photo_url")
    if not isinstance(value, str) or len(value) > 2048:
        return None
    try:
        parsed = urlparse(value)
        host = (parsed.hostname or "").lower()
    except ValueError:
        return None
    trusted_hosts = ("t.me", "telegram.org", "telegram-cdn.org", "telesco.pe")
    if parsed.scheme != "https" or parsed.username or parsed.password:
        return None
    if not any(host == domain or host.endswith("." + domain) for domain in trusted_hosts):
        return None
    return value


async def get_current_tenant(authorization: Optional[str] = Header(None)) -> Dict[str, Any]:
    """Dependency to extract authenticated tenant from Bearer token"""
    if not JWT_SECRET:
        raise HTTPException(status_code=503, detail="MiniApp kimlik doğrulaması yapılandırılmamış")
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing or invalid token"
        )
    token = authorization.split(" ")[1]
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        role = await db.get_membership(int(payload["tenant_id"]), int(payload["telegram_id"]))
        if not role:
            raise HTTPException(status_code=401, detail="Çalışma alanı erişimi kaldırılmış")
        if await db.is_super_admin(int(payload["telegram_id"])):
            role = "super_admin"
        return {**payload, "role": role}
    except HTTPException:
        raise
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token expired")
    except Exception:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")


ROLE_RANK = {"viewer": 0, "editor": 1, "admin": 2, "owner": 3, "super_admin": 4}


def require_tenant_role(current_tenant: Dict[str, Any], minimum: str) -> None:
    if ROLE_RANK.get(current_tenant.get("role", ""), -1) < ROLE_RANK[minimum]:
        raise HTTPException(status_code=403, detail="Bu işlem için çalışma alanı yetkisi gerekli")


# ---------------- SCHEMAS ---------------- #


class TelegramAuthRequest(BaseModel):
    init_data: str


class TelegramWebLoginRequest(BaseModel):
    auth: Dict[str, Any]


class WebAdminLoginRequest(BaseModel):
    telegram_id: Optional[int] = None
    username: Optional[str] = None
    admin_secret: Optional[str] = None


class SwitchWorkspaceRequest(BaseModel):
    tenant_id: int


class TeamInvitationRequest(BaseModel):
    telegram_id: int = Field(gt=0)
    role: Literal["admin", "editor", "viewer"]


class BotAutomationRequest(BaseModel):
    enabled: bool


class BotPauseRequest(BaseModel):
    paused: bool


class SendCodeRequest(BaseModel):
    phone: str
    bot_name: Optional[str] = "Bot"


class VerifyCodeRequest(BaseModel):
    session_id: str
    code: str


class Verify2FARequest(BaseModel):
    session_id: str
    password: str


class GroupToggleRequest(BaseModel):
    group_id: int
    is_active: bool


ARAYIS_GROUP_TERMS = ("arayis", "tanisma", "eslesme", "sohbet", "dating")


def is_arayis_group(title: str, username: Optional[str] = None) -> bool:
    """Suggest likely conversation groups by title or username; never auto-approve."""
    raw = f"{title} {username or ''}".casefold().replace("ı", "i")
    normalized = "".join(
        char for char in unicodedata.normalize("NFKD", raw) if not unicodedata.combining(char)
    )
    return any(term in normalized for term in ARAYIS_GROUP_TERMS)


class TemplateSaveRequest(BaseModel):
    template_id: Optional[int] = None
    template_text: str = Field(min_length=1, max_length=4096)
    interval_minutes: int = Field(default=1440, ge=30, le=10080)


class BroadcastCreateRequest(BaseModel):
    template_id: int = Field(gt=0)


class LeadStatusUpdateRequest(BaseModel):
    status: str = Field(min_length=1, max_length=32)
    notes: Optional[str] = Field(default=None, max_length=1000)


class BaronMessagesRequest(BaseModel):
    revision: str = Field(min_length=64, max_length=64)
    messages: List[str] = Field(min_length=1, max_length=500)


class BaronPanelRequest(BaseModel):
    announcements_enabled: bool
    group_ids: List[int]
    interval_minutes: int = Field(
        default=BARON_DEFAULT_INTERVAL_MINUTES,
        ge=BARON_MIN_INTERVAL_MINUTES,
        le=BARON_MAX_INTERVAL_MINUTES,
    )
    reply_mode: Literal["manual", "gpt", "hybrid", "manualplus"] = "hybrid"
    tone: Literal[
        "professional", "authoritative", "casual", "dark", "mystic", "flirty"
    ] = "professional"
    humanizer_enabled: bool = True


class DMServiceItem(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=240)
    price: str = Field(default="", max_length=80)


class DMSettingsRequest(BaseModel):
    is_enabled: bool = True
    welcome_message: str = Field(default="Selam! Nasıl yardımcı olabilirim?", max_length=1000)
    rules: List[Dict[str, str]] = []
    character_id: str = Field(default="custom", max_length=80)
    custom_prompt: str = Field(default="", max_length=4000)
    gpt_enabled: bool = False
    first_reply_enabled: bool = False
    first_reply_text: str = Field(default="", max_length=1000)
    services: List[DMServiceItem] = Field(default_factory=list, max_length=20)
    invite_text: str = Field(default="", max_length=240)
    invite_url: str = Field(default="", max_length=500)


class AccountDMSettingsRequest(BaseModel):
    is_enabled: bool = False
    gpt_enabled: bool = False
    first_reply_enabled: bool = False
    first_reply_text: str = Field(default="", max_length=1000)
    welcome_message: str = Field(default="", max_length=1000)
    services: List[DMServiceItem] = Field(default_factory=list, max_length=20)
    invite_text: str = Field(default="", max_length=240)
    invite_url: str = Field(default="", max_length=500)
    persona_prompt: str = Field(default="", max_length=4000)
    tone: Literal["warm", "flirty", "professional"] = "warm"
    adult_mode_enabled: bool = False


class AdultVerificationRequest(BaseModel):
    connection_id: str = Field(min_length=3, max_length=256)
    chat_id: int = Field(gt=0)
    verified: bool
    verification_note: str = Field(min_length=10, max_length=240)


class InvoiceCreateRequest(BaseModel):
    bot_id: Optional[int] = None
    account_id: Optional[int] = None
    item_type: Literal["intro_week", "bot_subscription", "gpt_addon"]


class StarsRefundRequest(BaseModel):
    telegram_payment_charge_id: str = Field(min_length=3, max_length=256)
    reason: str = Field(min_length=3, max_length=500)


class PaymentSupportReplyRequest(BaseModel):
    response: str = Field(min_length=1, max_length=1500)
    request_id: str = Field(min_length=8, max_length=100)


class SwitchCarrierRequest(BaseModel):
    account_id: int
    carrier: Literal["userbot", "business"]


class ThreadStateRequest(BaseModel):
    account_id: int
    connection_id: str
    chat_id: int
    is_paused: bool
    human_takeover: bool = False


class CreatorMediaRequest(BaseModel):
    account_id: int
    creator_name: str = Field(min_length=2, max_length=50)
    media_type: Literal["photo", "video", "bundle"]
    title: str = Field(min_length=2, max_length=120)
    description: str = Field(default="", max_length=500)
    storage_path: str = Field(min_length=3, max_length=4000)


class CreatorOfferRequest(BaseModel):
    media_id: int
    seller_name: str = Field(min_length=2, max_length=50)
    stars_price: int = Field(ge=1, le=25000)


class ShopInvoiceRequest(BaseModel):
    init_data: str = Field(min_length=1, max_length=8192)


class ShopOrderHistoryRequest(BaseModel):
    init_data: str = Field(min_length=1, max_length=8192)


class CreatorStoreRequest(BaseModel):
    account_id: int = Field(gt=0)
    display_name: str = Field(min_length=2, max_length=80)
    description: str = Field(default="", max_length=1000)
    support_contact: str = Field(default="", max_length=200)
    refund_policy: str = Field(default="", max_length=4000)
    terms_policy: str = Field(default="", max_length=4000)
    is_active: bool = True


class CreatorStoreProductRequest(BaseModel):
    account_id: int = Field(gt=0)
    product_id: Optional[int] = Field(default=None, gt=0)
    title: str = Field(min_length=2, max_length=120)
    description: str = Field(default="", max_length=1000)
    product_type: Literal["digital", "vip"]
    stars_price: int = Field(ge=1, le=25000)
    delivery_text: str = Field(default="", max_length=10000)
    delivery_file_paths: List[str] = Field(default_factory=list, max_items=10)
    vip_channel_id: Optional[int] = None
    vip_duration_days: Optional[int] = Field(default=None, ge=1, le=30)
    stock_quantity: Optional[int] = Field(default=None, ge=0)
    is_active: bool = True


class CreatorStoreRefundRequest(BaseModel):
    account_id: int = Field(gt=0)
    reason: str = Field(min_length=3, max_length=500)


class CreatorPublishRequest(BaseModel):
    chat_id: int = Field(gt=0)
    request_id: str = Field(default_factory=lambda: uuid.uuid4().hex, min_length=8, max_length=80)


class CreditGrantRequest(BaseModel):
    tenant_id: int = Field(gt=0)
    amount: int = Field(gt=0, le=MAX_ADMIN_CREDIT_GRANT)
    note: str = Field(min_length=3, max_length=500)
    request_id: str = Field(min_length=8, max_length=100)


class LicenseExtensionRequest(BaseModel):
    tenant_id: int = Field(gt=0)
    bot_id: int = Field(gt=0)
    item_type: Literal["bot_subscription", "gpt_addon"]
    days: int = Field(ge=1, le=365)
    note: str = Field(min_length=3, max_length=500)
    request_id: str = Field(min_length=8, max_length=100)


class CreditRedeemRequest(BaseModel):
    bot_id: int = Field(gt=0)
    item_type: Literal["bot_subscription", "gpt_addon"]
    request_id: str = Field(min_length=8, max_length=100)


# ---------------- AUTH ENDPOINTS ---------------- #


@app.post("/api/auth/telegram")
async def authenticate_telegram(req: TelegramAuthRequest) -> Dict[str, Any]:
    """
    Authenticate Telegram user via MiniApp initData.
    Auto-registers tenant and returns JWT token.
    """
    if not BOT_TOKEN or not JWT_SECRET:
        raise HTTPException(status_code=503, detail="MiniApp kimlik doğrulaması yapılandırılmamış")
    user_data: Optional[Dict[str, Any]] = verify_telegram_init_data(req.init_data, BOT_TOKEN)

    if not user_data:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Geçersiz Telegram oturum doğrulaması (Invalid initData)",
        )

    telegram_id = int(user_data["id"])
    username: Optional[str] = str(user_data["username"]) if user_data.get("username") else None
    first_name: Optional[str] = (
        str(user_data["first_name"]) if user_data.get("first_name") else None
    )
    last_name: Optional[str] = str(user_data["last_name"]) if user_data.get("last_name") else None

    tenant = await db.get_or_create_tenant(
        telegram_id=telegram_id,
        username=username,
        first_name=first_name,
        last_name=last_name,
        photo_url=telegram_photo_url(user_data),
    )
    membership_role = await db.get_membership(int(tenant["id"]), telegram_id) or "owner"
    if await db.is_super_admin(telegram_id):
        membership_role = "super_admin"
    await db.record_audit_event(
        int(tenant["id"]),
        "auth",
        "auth.login",
        "Telegram MiniApp girişi başarılı",
        actor_telegram_id=telegram_id,
        actor_role=membership_role,
        target_type="tenant",
        target_id=tenant["id"],
    )

    token = create_tenant_jwt(tenant["id"], telegram_id, membership_role)

    return {
        "success": True,
        "token": token,
        "tenant": tenant,
        "user": user_data,
        "membership_role": membership_role,
    }


def verify_telegram_web_login(auth: Dict[str, Any], bot_token: str) -> Optional[Dict[str, Any]]:
    """Verify Telegram Login Widget data; its HMAC key differs from MiniApp initData."""
    try:
        received_hash = auth.get("hash")
        if not isinstance(received_hash, str) or len(received_hash) != 64:
            return None
        values = {key: value for key, value in auth.items() if key != "hash"}
        if not values or any(
            not isinstance(key, str) or not isinstance(value, (str, int)) or isinstance(value, bool)
            for key, value in values.items()
        ):
            return None
        telegram_id = int(values["id"])
        auth_date = int(values["auth_date"])
        if telegram_id <= 0 or abs(time.time() - auth_date) > 600:
            return None
        check_string = "\n".join(f"{key}={value}" for key, value in sorted(values.items()))
        secret = hashlib.sha256(bot_token.encode()).digest()
        calculated_hash = hmac.new(secret, check_string.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(calculated_hash, received_hash):
            return None
        return {
            "id": telegram_id,
            **{
                key: str(values[key])
                for key in ("first_name", "last_name", "username", "photo_url")
                if key in values
            },
        }
    except (KeyError, TypeError, ValueError):
        return None


@app.post("/api/auth/telegram-login")
async def authenticate_telegram_web(req: TelegramWebLoginRequest) -> Dict[str, Any]:
    """Issue the same tenant JWT after a verified website Telegram login."""
    if not BOT_TOKEN or not JWT_SECRET:
        raise HTTPException(status_code=503, detail="Telegram web girişi yapılandırılmamış")
    user_data = verify_telegram_web_login(req.auth, BOT_TOKEN)
    if not user_data:
        raise HTTPException(status_code=401, detail="Telegram web girişi doğrulanamadı")
    telegram_id = int(user_data["id"])
    tenant = await db.get_or_create_tenant(
        telegram_id=telegram_id,
        username=user_data.get("username"),
        first_name=user_data.get("first_name"),
        last_name=user_data.get("last_name"),
        photo_url=telegram_photo_url(user_data),
    )
    membership_role = await db.get_membership(int(tenant["id"]), telegram_id) or "owner"
    if await db.is_super_admin(telegram_id):
        membership_role = "super_admin"
    await db.record_audit_event(
        int(tenant["id"]),
        "auth",
        "auth.login",
        "Telegram web girişi başarılı",
        actor_telegram_id=telegram_id,
        actor_role=membership_role,
        target_type="tenant",
        target_id=tenant["id"],
    )
    return {
        "success": True,
        "token": create_tenant_jwt(tenant["id"], telegram_id, membership_role),
        "tenant": tenant,
        "user": user_data,
        "membership_role": membership_role,
    }


@app.post("/api/auth/web-admin-login")
async def authenticate_web_admin(req: WebAdminLoginRequest, request: Request) -> Dict[str, Any]:
    """
    Direct Web / Admin login for panel operators accessing via browser.
    Validates admin secret against JWT_SECRET, ADMIN_BOT_TOKEN, or environment admin passwords.
    In local development (127.0.0.1/localhost), defaults to configured GAVATCORE_ADMIN_ID.
    """
    if not JWT_SECRET:
        raise HTTPException(status_code=503, detail="MiniApp kimlik doğrulaması yapılandırılmamış")

    client_host = request.client.host if request.client else ""
    is_local = (
        client_host in ("127.0.0.1", "localhost", "::1", "testclient")
        and not request.headers.get("cf-connecting-ip")
    )
    configured_admin_id = int(
        os.getenv("ADMIN_USER_ID") or os.getenv("GAVATCORE_ADMIN_ID") or "656271026"
    )
    configured_secrets = {
        JWT_SECRET,
        BOT_TOKEN,
        os.getenv("ADMIN_PASSWORD", ""),
        os.getenv("ADMIN_BOT_TOKEN", ""),
    }
    configured_secrets.discard("")

    secret_provided = (req.admin_secret or "").strip()
    is_authorized_secret = secret_provided in configured_secrets or (
        is_local and not secret_provided
    )

    if not is_authorized_secret:
        raise HTTPException(
            status_code=401,
            detail="Geçersiz yönetici parolası veya gizli anahtar",
        )

    telegram_id = (
        req.telegram_id if req.telegram_id and req.telegram_id > 0 else configured_admin_id
    )
    username = (req.username or os.getenv("ADMIN_USERNAME") or "Baron").strip().lstrip("@")

    tenant = await db.get_or_create_tenant(
        telegram_id=telegram_id,
        username=username,
        first_name="Yönetici",
        last_name="",
        photo_url=None,
    )
    membership_role = await db.get_membership(int(tenant["id"]), telegram_id) or "owner"
    if await db.is_super_admin(telegram_id):
        membership_role = "super_admin"

    await db.record_audit_event(
        int(tenant["id"]),
        "auth",
        "auth.login",
        "Doğrudan Web Yönetici Girişi başarılı",
        actor_telegram_id=telegram_id,
        actor_role=membership_role,
        target_type="tenant",
        target_id=tenant["id"],
    )

    token = create_tenant_jwt(tenant["id"], telegram_id, membership_role)
    return {
        "success": True,
        "token": token,
        "tenant": tenant,
        "user": {
            "id": telegram_id,
            "username": username,
            "first_name": "Yönetici",
        },
        "membership_role": membership_role,
    }


@app.get("/api/auth/me")
async def authenticated_profile(
    current_tenant: Dict[str, Any] = Depends(get_current_tenant)
) -> Dict[str, Any]:
    tenant = await db.get_workspace_profile(current_tenant["tenant_id"])
    user = await db.get_user_profile(current_tenant["telegram_id"])
    if not tenant or not user:
        raise HTTPException(status_code=401, detail="Hesap bulunamadı")
    return {"tenant": tenant, "user": user, "membership_role": current_tenant["role"]}


@app.get("/api/workspaces")
async def list_workspaces(
    current_tenant: Dict[str, Any] = Depends(get_current_tenant)
) -> Dict[str, Any]:
    return {
        "current_tenant_id": current_tenant["tenant_id"],
        "workspaces": await db.list_memberships(current_tenant["telegram_id"]),
        "pending_invitations": await db.pending_invitations(current_tenant["telegram_id"]),
    }


@app.post("/api/workspaces/switch")
async def switch_workspace(
    req: SwitchWorkspaceRequest, current_tenant: Dict[str, Any] = Depends(get_current_tenant)
) -> Dict[str, Any]:
    role = await db.get_membership(req.tenant_id, current_tenant["telegram_id"])
    if not role:
        raise HTTPException(status_code=403, detail="Bu çalışma alanına erişiminiz yok")
    await db.record_audit_event(
        req.tenant_id,
        "workspace",
        "workspace.switched",
        "Kullanıcı bu çalışma alanına geçti",
        actor_telegram_id=int(current_tenant["telegram_id"]),
        actor_role=role,
        target_type="tenant",
        target_id=req.tenant_id,
    )
    return {
        "token": create_tenant_jwt(req.tenant_id, current_tenant["telegram_id"], role),
        "tenant": await db.get_workspace_profile(req.tenant_id),
        "user": await db.get_user_profile(current_tenant["telegram_id"]),
        "membership_role": role,
    }


@app.get("/api/team")
async def list_team(current_tenant: Dict[str, Any] = Depends(get_current_tenant)) -> Dict[str, Any]:
    return await db.list_team(current_tenant["tenant_id"])


@app.get("/api/audit-events")
async def list_audit_events(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    category: Optional[str] = Query(None, max_length=64),
    outcome: Optional[str] = Query(None, max_length=32),
    actor_telegram_id: Optional[int] = Query(None, gt=0),
    search: Optional[str] = Query(None, max_length=120),
    date_from: Optional[str] = Query(None, max_length=40),
    date_to: Optional[str] = Query(None, max_length=40),
    current_tenant: Dict[str, Any] = Depends(get_current_tenant),
) -> Dict[str, Any]:
    """Owner/admin-only, tenant-scoped append-only management audit trail."""
    require_tenant_role(current_tenant, "admin")
    return await db.list_audit_events(
        int(current_tenant["tenant_id"]),
        limit=limit,
        offset=offset,
        category=category,
        outcome=outcome,
        actor_telegram_id=actor_telegram_id,
        search=search,
        date_from=date_from,
        date_to=date_to,
    )


@app.post("/api/team/invitations")
async def invite_team_member(
    req: TeamInvitationRequest, current_tenant: Dict[str, Any] = Depends(get_current_tenant)
) -> Dict[str, Any]:
    require_tenant_role(current_tenant, "admin")
    if req.role == "admin":
        require_tenant_role(current_tenant, "owner")
    try:
        invitation_id = await db.create_invitation(
            current_tenant["tenant_id"], req.telegram_id, req.role, current_tenant["telegram_id"]
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"invitation_id": invitation_id, "expires_in_days": 7}


@app.post("/api/team/invitations/{invitation_id}/accept")
async def accept_team_invitation(
    invitation_id: int, current_tenant: Dict[str, Any] = Depends(get_current_tenant)
) -> Dict[str, Any]:
    tenant_id = await db.accept_invitation(invitation_id, current_tenant["telegram_id"])
    if not tenant_id:
        raise HTTPException(status_code=404, detail="Geçerli davet bulunamadı")
    return {"tenant_id": tenant_id, "message": "Daveti kabul ettiniz"}


@app.delete("/api/team/invitations/{invitation_id}")
async def revoke_team_invitation(
    invitation_id: int, current_tenant: Dict[str, Any] = Depends(get_current_tenant)
) -> Dict[str, Any]:
    require_tenant_role(current_tenant, "admin")
    await db.revoke_invitation(current_tenant["tenant_id"], invitation_id)
    return {"success": True}


@app.delete("/api/team/members/{telegram_id}")
async def remove_team_member(
    telegram_id: int, current_tenant: Dict[str, Any] = Depends(get_current_tenant)
) -> Dict[str, Any]:
    if telegram_id != current_tenant["telegram_id"]:
        require_tenant_role(current_tenant, "admin")
    role = await db.get_membership(current_tenant["tenant_id"], telegram_id)
    if not role:
        raise HTTPException(status_code=404, detail="Üye bulunamadı")
    if role == "owner":
        raise HTTPException(status_code=403, detail="Sahip çalışma alanından çıkarılamaz")
    if (
        role == "admin"
        and current_tenant["role"] != "owner"
        and telegram_id != current_tenant["telegram_id"]
    ):
        raise HTTPException(status_code=403, detail="Yöneticiyi yalnızca sahip çıkarabilir")
    await db.remove_member(current_tenant["tenant_id"], telegram_id)
    if telegram_id == current_tenant["telegram_id"]:
        personal = await db.get_user_profile(telegram_id)
        own = next(
            (
                workspace
                for workspace in await db.list_memberships(telegram_id)
                if workspace["role"] == "owner"
            ),
            None,
        )
        if not own or not personal:
            raise HTTPException(status_code=500, detail="Kişisel çalışma alanı bulunamadı")
        return {
            "success": True,
            "token": create_tenant_jwt(own["tenant_id"], telegram_id, "owner"),
            "tenant": await db.get_workspace_profile(own["tenant_id"]),
            "user": personal,
            "membership_role": "owner",
        }
    return {"success": True}


# ---------------- ONBOARDING ENDPOINTS (TELETHON) ---------------- #


@app.post("/api/bots/send-code")
async def send_verification_code(
    req: SendCodeRequest, current_tenant: Dict[str, Any] = Depends(get_current_tenant)
) -> Dict[str, Any]:
    """
    Step 1: Start login with userbot phone number and send SMS / Telegram code.
    """
    require_tenant_role(current_tenant, "admin")
    clean_phone = req.phone.strip().replace(" ", "").replace("-", "")
    if not clean_phone.startswith("+"):
        clean_phone = "+" + clean_phone

    tenant_id = current_tenant["tenant_id"]
    session_id = f"onboard_{tenant_id}_{uuid.uuid4().hex[:8]}"

    client = TelegramClient(StringSession(), API_ID, API_HASH)
    try:
        await client.connect()
        code_request = await client.send_code_request(clean_phone)

        # Save active onboarding session
        active_onboarding_sessions[session_id] = {
            "client": client,
            "phone": clean_phone,
            "phone_code_hash": code_request.phone_code_hash,
            "bot_name": req.bot_name or f"Bot {clean_phone[-4:]}",
            "tenant_id": tenant_id,
            "telegram_id": current_tenant["telegram_id"],
            "created_at": time.time(),
        }

        return {
            "success": True,
            "session_id": session_id,
            "phone": clean_phone,
            "message": "Doğrulama kodu Telegram uygulamanıza veya telefonunuza gönderildi.",
        }

    except PhoneNumberInvalidError:
        await client.disconnect()
        raise HTTPException(
            status_code=400, detail="Geçersiz telefon numarası. Lütfen kontrol edin."
        )
    except Exception as e:
        await client.disconnect()
        logger.error(f"Send code error: {e}")
        raise HTTPException(status_code=500, detail=f"Kod gönderme hatası: {str(e)}")


@app.post("/api/bots/verify-code")
async def verify_code(
    req: VerifyCodeRequest, current_tenant: Dict[str, Any] = Depends(get_current_tenant)
) -> Dict[str, Any]:
    """
    Step 2: Verify code. If 2FA enabled, returns needs_2fa=True. Otherwise connects bot.
    """
    require_tenant_role(current_tenant, "admin")
    session_info = active_onboarding_sessions.get(req.session_id)
    if not session_info:
        raise HTTPException(
            status_code=400,
            detail="Oturum süresi doldu veya bulunamadı. Lütfen tekrar kod isteyin.",
        )

    if (
        session_info["tenant_id"] != current_tenant["tenant_id"]
        or session_info.get("telegram_id") != current_tenant["telegram_id"]
    ):
        raise HTTPException(status_code=403, detail="Yetkisiz oturum erişimi")

    client: TelegramClient = session_info["client"]
    phone = session_info["phone"]
    phone_code_hash = session_info["phone_code_hash"]

    try:
        await client.sign_in(phone=phone, code=req.code.strip(), phone_code_hash=phone_code_hash)

        # Successful sign-in without 2FA
        me = await client.get_me()
        session_string = client.session.save()

        bot_id = await db.save_or_update_bot(
            tenant_id=current_tenant["tenant_id"],
            phone=phone,
            bot_name=session_info["bot_name"],
            session_string=session_string,
            telegram_user_id=me.id,
            trial_days=0,
            created_by_telegram_id=int(current_tenant["telegram_id"]),
        )

        # Automatically fetch groups from Telegram
        groups = await _fetch_and_sync_dialogs(client, bot_id)
        await client.disconnect()
        active_onboarding_sessions.pop(req.session_id, None)

        return {
            "success": True,
            "needs_2fa": False,
            "bot_id": bot_id,
            "bot_name": session_info["bot_name"],
            "group_count": len(groups),
            "user": {
                "id": me.id,
                "first_name": me.first_name,
                "username": me.username,
                "phone": me.phone,
            },
        }

    except SessionPasswordNeededError:
        return {
            "success": False,
            "needs_2fa": True,
            "requires_2fa": True,
            "message": "Hesabınızda İki Adımlı Doğrulama (2FA) aktif. Lütfen şifrenizi girin.",
        }
    except PhoneCodeInvalidError:
        raise HTTPException(status_code=400, detail="Girdiğiniz kod hatalı. Lütfen tekrar deneyin.")
    except PhoneCodeExpiredError:
        raise HTTPException(
            status_code=400, detail="Kodun geçerlilik süresi doldu. Lütfen yeni kod isteyin."
        )
    except ValueError as exc:
        await client.disconnect()
        active_onboarding_sessions.pop(req.session_id, None)
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as e:
        logger.error(f"Verify code error: {e}")
        raise HTTPException(status_code=500, detail=f"Doğrulama hatası: {str(e)}")


@app.post("/api/bots/verify-2fa")
async def verify_2fa(
    req: Verify2FARequest, current_tenant: Dict[str, Any] = Depends(get_current_tenant)
) -> Dict[str, Any]:
    """
    Step 3: Verify 2FA Cloud Password if requested.
    """
    require_tenant_role(current_tenant, "admin")
    session_info = active_onboarding_sessions.get(req.session_id)
    if not session_info:
        raise HTTPException(status_code=400, detail="Oturum bulunamadı veya süresi doldu.")

    if (
        session_info["tenant_id"] != current_tenant["tenant_id"]
        or session_info.get("telegram_id") != current_tenant["telegram_id"]
    ):
        raise HTTPException(status_code=403, detail="Yetkisiz erişim")

    client: TelegramClient = session_info["client"]

    try:
        await client.sign_in(password=req.password)
        me = await client.get_me()
        session_string = client.session.save()

        bot_id = await db.save_or_update_bot(
            tenant_id=current_tenant["tenant_id"],
            phone=session_info["phone"],
            bot_name=session_info["bot_name"],
            session_string=session_string,
            telegram_user_id=me.id,
            trial_days=0,
            created_by_telegram_id=int(current_tenant["telegram_id"]),
        )

        groups = await _fetch_and_sync_dialogs(client, bot_id)
        await client.disconnect()
        active_onboarding_sessions.pop(req.session_id, None)

        return {
            "success": True,
            "bot_id": bot_id,
            "bot_name": session_info["bot_name"],
            "group_count": len(groups),
            "user": {
                "id": me.id,
                "first_name": me.first_name,
                "username": me.username,
                "phone": me.phone,
            },
        }
    except PasswordHashInvalidError:
        raise HTTPException(
            status_code=400, detail="2FA şifresi yanlış. Lütfen tekrar kontrol edin."
        )
    except ValueError as exc:
        await client.disconnect()
        active_onboarding_sessions.pop(req.session_id, None)
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as e:
        logger.error(f"Verify 2FA error: {e}")
        raise HTTPException(status_code=500, detail=f"2FA doğrulama hatası: {str(e)}")


async def _fetch_and_sync_dialogs(client: TelegramClient, bot_id: int) -> List[Dict[str, Any]]:
    """Helper to fetch all joined groups/supergroups and sync to DB"""
    groups = []
    try:
        async for dialog in client.iter_dialogs():
            if dialog.is_group:
                entity = dialog.entity
                banned = getattr(entity, "banned_rights", None)
                default_banned = getattr(entity, "default_banned_rights", None)
                is_admin = bool(
                    getattr(entity, "creator", False) or getattr(entity, "admin_rights", None)
                )
                groups.append(
                    {
                        "telegram_group_id": dialog.id,
                        "group_title": dialog.name or "İsimsiz Grup",
                        "group_username": getattr(entity, "username", None),
                        "member_count": getattr(entity, "participants_count", 0) or 0,
                        "can_send_messages": not bool(
                            getattr(banned, "send_messages", False)
                            or (getattr(default_banned, "send_messages", False) and not is_admin)
                        ),
                    }
                )
        await db.sync_bot_groups(bot_id, groups)
    except Exception as e:
        logger.error(f"Error fetching dialogs for bot {bot_id}: {e}")
    return groups


# ---------------- BOT MANAGEMENT ENDPOINTS ---------------- #


async def require_baron_admin(
    current_tenant: Dict[str, Any] = Depends(get_current_tenant),
) -> Dict[str, Any]:
    if await db.is_super_admin(int(current_tenant.get("telegram_id", 0))):
        return current_tenant
    require_tenant_role(current_tenant, "owner")
    workspace = await db.get_workspace_profile(int(current_tenant["tenant_id"]))
    if not workspace or int(workspace["telegram_id"]) != int(current_tenant["telegram_id"]):
        raise HTTPException(status_code=403, detail="Baron çalışma alanı sahibi gerekli")
    raw = ",".join(
        os.getenv(key, "") for key in ("ADMIN_USER_IDS", "ADMIN_IDS", "AUTHORIZED_USERS")
    )
    admin_ids = {
        int(item.strip()) for item in raw.replace(";", ",").split(",") if item.strip().isdigit()
    }
    if not admin_ids:
        raise HTTPException(status_code=503, detail="Baron panel yöneticisi yapılandırılmamış")
    if int(current_tenant.get("telegram_id", 0)) not in admin_ids:
        raise HTTPException(status_code=403, detail="Baron yönetim yetkisi gerekli")
    return current_tenant


async def require_baron_message_admin(
    current_tenant: Dict[str, Any] = Depends(get_current_tenant),
) -> Dict[str, Any]:
    """The system persona is private to its own live super-admin workspace."""
    if not await db.is_super_admin(
        int(current_tenant["telegram_id"]), int(current_tenant["tenant_id"])
    ):
        raise HTTPException(status_code=403, detail="Baron mesajları için süper yönetici gerekli")
    return current_tenant


def read_baron_runtime() -> Dict[str, Any]:
    if not BARON_CAMPAIGN_DB.exists():
        return {
            "active": False,
            "panel_connected": False,
            "last_heartbeat_at": None,
            "posted_groups": 0,
            "dm_messages": 0,
            "deliveries": {"total": 0, "sent": 0, "failed": 0},
        }
    try:
        with sqlite3.connect(f"file:{BARON_CAMPAIGN_DB}?mode=ro", uri=True) as connection:
            row = connection.execute(
                "SELECT value FROM state WHERE key='campaign_heartbeat'"
            ).fetchone()
            version = connection.execute(
                "SELECT value FROM state WHERE key='campaign_panel_version'"
            ).fetchone()
            next_send = connection.execute(
                "SELECT value FROM state WHERE key='campaign_next_send'"
            ).fetchone()
            posted = connection.execute("SELECT COUNT(*) FROM schedule WHERE cursor > 0").fetchone()
            dm_messages = connection.execute("SELECT COUNT(*) FROM dm_history").fetchone()
            deliveries = connection.execute(
                """SELECT COUNT(*), COALESCE(SUM(status='sent'),0),
                          COALESCE(SUM(status='failed'),0), MAX(created)
                   FROM broadcast_deliveries"""
            ).fetchone()
            recent = connection.execute(
                """SELECT run_id,chat,status,error,created FROM broadcast_deliveries
                   ORDER BY id DESC LIMIT 20"""
            ).fetchall()
        heartbeat = int(row[0]) if row else None
        active = bool(heartbeat and time.time() - heartbeat < 90)
        return {
            "active": active,
            "panel_connected": bool(active and version and int(version[0]) >= 1),
            "last_heartbeat_at": heartbeat,
            "next_global_send_at": int(next_send[0]) if next_send else None,
            "posted_groups": int(posted[0]) if posted else 0,
            "dm_messages": int(dm_messages[0]) if dm_messages else 0,
            "deliveries": {
                "total": int(deliveries[0]) if deliveries else 0,
                "sent": int(deliveries[1]) if deliveries else 0,
                "failed": int(deliveries[2]) if deliveries else 0,
                "last_attempt_at": deliveries[3] if deliveries else None,
                "recent": [
                    {
                        "run_id": row[0],
                        "chat": row[1],
                        "status": row[2],
                        "error": row[3],
                        "created": row[4],
                    }
                    for row in recent
                ],
            },
        }
    except (OSError, sqlite3.Error):
        return {
            "active": False,
            "panel_connected": False,
            "last_heartbeat_at": None,
            "posted_groups": 0,
            "dm_messages": 0,
            "deliveries": {"total": 0, "sent": 0, "failed": 0},
        }


async def baron_group_catalog(tenant_id: int) -> List[Dict[str, Any]]:
    """Use the linked Asil Baron bot's discovered groups if the campaign is offline."""
    groups = read_group_catalog()
    if groups:
        return groups
    expected_phone = os.getenv("GAVATCORE_SYSTEM_PHONE", "")
    if not expected_phone:
        return []
    for bot in await db.get_tenant_bots(tenant_id):
        if bot.get("phone") != expected_phone or not bot.get("has_session"):
            continue
        return [
            {
                "id": int(group["telegram_group_id"]),
                "title": group["group_title"],
                "username": group.get("group_username") or "",
                "can_send_messages": bool(group.get("can_send_messages")),
            }
            for group in await db.get_bot_groups(int(bot["id"]))
        ]
    return []


@app.get("/api/admin/baron")
async def get_baron_panel(
    _admin: Dict[str, Any] = Depends(require_baron_admin),
) -> Dict[str, Any]:
    settings = read_panel_settings()
    selected = set(settings.get("group_ids", [])) if settings else set()
    campaign_config = load_baron_campaign()
    approved = {
        group["id"]
        for group in campaign_config["broadcast"]["groups"]
        if group.get("permission_confirmed") is True
    }
    groups = await baron_group_catalog(int(_admin.get("tenant_id", 0)))
    for group in groups:
        group["is_arayis_candidate"] = is_arayis_group(
            group.get("title", ""), group.get("username")
        )
        group["permission_confirmed"] = group.get("id") in approved
        group["selected"] = group.get("id") in selected and group["permission_confirmed"]
    return {
        "success": True,
        "managed": bool(settings and "announcements_enabled" in settings),
        "settings": settings or {},
        "groups": groups,
        "legacy_broadcast_enabled": bool(campaign_config["broadcast"]["enabled"]),
        "runtime": read_baron_runtime(),
        "broadcast_limits": {
            "minimum_minutes": BARON_MIN_INTERVAL_MINUTES,
            "maximum_minutes": BARON_MAX_INTERVAL_MINUTES,
            "default_minutes": BARON_DEFAULT_INTERVAL_MINUTES,
        },
    }


@app.post("/api/admin/baron")
async def save_baron_panel(
    req: BaronPanelRequest,
    _admin: Dict[str, Any] = Depends(require_baron_admin),
) -> Dict[str, Any]:
    catalog = {
        int(group["id"]): group
        for group in await baron_group_catalog(int(_admin.get("tenant_id", 0)))
        if group.get("id") is not None
    }
    approved = {
        group["id"]
        for group in load_baron_campaign()["broadcast"]["groups"]
        if group.get("permission_confirmed") is True
    }
    selected = list(dict.fromkeys(req.group_ids))
    invalid = [
        group_id
        for group_id in selected
        if group_id not in approved
        or group_id not in catalog
        or not catalog[group_id].get("can_send_messages")
    ]
    if invalid:
        raise HTTPException(
            status_code=400,
            detail="Seçilen gruplardan bazıları izinli kampanya listesinde değil, bağlı değil veya yazma izni yok",
        )
    if len(selected) > 100:
        raise HTTPException(status_code=400, detail="En fazla 100 grup seçilebilir")
    if req.announcements_enabled and not selected:
        raise HTTPException(status_code=400, detail="Duyuruyu açmak için en az bir grup seçin")
    settings = update_panel_settings(
        {
            "announcements_enabled": req.announcements_enabled,
            "group_ids": selected,
            "interval_seconds": req.interval_minutes * 60,
            "reply_mode": req.reply_mode,
            "tone": req.tone,
            "humanizer_enabled": req.humanizer_enabled,
        }
    )
    return {"success": True, "settings": settings}


@app.post("/api/admin/baron/test-broadcast")
async def request_baron_test_broadcast(
    _admin: Dict[str, Any] = Depends(require_baron_admin),
) -> Dict[str, Any]:
    """Queue one explicit test pass; at most once per hour."""
    settings = read_panel_settings() or {}
    selected = [int(value) for value in settings.get("group_ids", [])]
    if not selected:
        raise HTTPException(status_code=400, detail="Önce en az bir grup seçip ayarları kaydedin")
    runtime = read_baron_runtime()
    if not runtime.get("panel_connected"):
        raise HTTPException(status_code=409, detail="Baron worker panele bağlı değil")
    request_id = int(time.time() * 1000)
    try:
        with sqlite3.connect(BARON_CAMPAIGN_DB) as connection:
            previous = connection.execute(
                "SELECT value FROM state WHERE key='manual_broadcast_request'"
            ).fetchone()
            if previous and request_id - int(previous[0]) < 3_600_000:
                raise HTTPException(
                    status_code=429, detail="Test yayını saatte bir kez başlatılabilir"
                )
            connection.execute(
                "INSERT OR REPLACE INTO state(key,value) VALUES('manual_broadcast_request',?)",
                (request_id,),
            )
            connection.commit()
    except HTTPException:
        raise
    except sqlite3.Error as exc:
        raise HTTPException(status_code=503, detail="Test yayını kuyruğa alınamadı") from exc
    return {"success": True, "request_id": request_id, "message": "Test yayını kuyruğa alındı"}


@app.get("/api/admin/leads")
async def get_admin_leads(
    category: Optional[str] = None,
    status: Optional[str] = None,
    min_score: int = 0,
    search: Optional[str] = None,
    limit: int = 100,
    offset: int = 0,
    current_tenant: Dict[str, Any] = Depends(get_current_tenant),
) -> Dict[str, Any]:
    require_tenant_role(current_tenant, "admin")
    from services.lead_agent.lead_db import LeadDatabase
    ldb = LeadDatabase()
    leads = ldb.get_leads(
        status=status,
        category=category,
        min_score=min_score,
        search=search,
        limit=min(limit, 200),
        offset=offset,
    )
    stats = ldb.get_statistics()
    return {
        "success": True,
        "leads": leads,
        "stats": stats,
        "total": len(leads),
    }


@app.post("/api/admin/leads/{lead_id}/status")
async def update_admin_lead_status(
    lead_id: int,
    req: LeadStatusUpdateRequest,
    current_tenant: Dict[str, Any] = Depends(get_current_tenant),
) -> Dict[str, Any]:
    require_tenant_role(current_tenant, "admin")
    from services.lead_agent.lead_db import LeadDatabase
    ldb = LeadDatabase()
    updated = ldb.update_lead_status(lead_id, req.status, notes=req.notes)
    if not updated:
        raise HTTPException(status_code=404, detail="Lead bulunamadı")
    return {"success": True, "lead_id": lead_id, "status": req.status}


@app.get("/api/admin/baron/messages")
async def get_baron_messages(
    _admin: Dict[str, Any] = Depends(require_baron_message_admin),
) -> Dict[str, Any]:
    try:
        return read_message_bank(BARON_PERSONA)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        logger.error("Baron mesaj bankası okunamadı: %s", exc)
        raise HTTPException(status_code=503, detail="Hazır mesajlar okunamadı") from exc


@app.put("/api/admin/baron/messages")
async def put_baron_messages(
    req: BaronMessagesRequest,
    _admin: Dict[str, Any] = Depends(require_baron_message_admin),
) -> Dict[str, Any]:
    try:
        return save_message_bank(BARON_PERSONA, req.messages, req.revision)
    except MessageBankConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OSError as exc:
        logger.error("Baron mesaj bankası kaydedilemedi: %s", exc)
        raise HTTPException(status_code=503, detail="Hazır mesajlar kaydedilemedi") from exc


async def get_accessible_bot(bot_id: int, current_tenant: Dict[str, Any]) -> Dict[str, Any]:
    bot = await db.get_bot_by_id(bot_id, current_tenant["tenant_id"])
    if not bot and await db.is_super_admin(
        int(current_tenant.get("telegram_id") or 0), int(current_tenant["tenant_id"])
    ):
        bot = await db.get_bot_by_id(bot_id)
    if not bot:
        raise HTTPException(status_code=404, detail="Bot bulunamadı")
    return bot


def resolve_bot_persona_file(bot: Dict[str, Any]) -> tuple[Path, bool]:
    phone = (bot.get("phone") or "").strip()
    name = (bot.get("bot_name") or "").lower().strip()
    system_phone = os.getenv("GAVATCORE_SYSTEM_PHONE", "+905325566496")

    # 1. Baron
    if (system_phone and phone == system_phone) or "baron" in name:
        return BARON_PERSONA, True

    # 2. Lara
    if "+15157448533" in phone or "lara" in name or "yayinci" in name:
        target = DATA_DIR / "personas/yayincilaraniz.json"
        if not target.exists():
            target = DATA_DIR / "personas/yayincilara.json"
        return target, False

    # 3. BabaGavat
    if "+905341270212" in phone or "gavat" in name or "baba" in name:
        target = DATA_DIR / "personas/gawatbaba.json"
        if not target.exists():
            target = DATA_DIR / "personas/babagavat.json"
        return target, False

    # 4. Geisha
    if "+19142879542" in phone or "geisha" in name:
        target = DATA_DIR / "personas/geishanizx.json"
        if not target.exists():
            target = DATA_DIR / "personas/xxxgeisha.json"
        return target, False

    # 5. Clean name
    clean_name = "".join(c for c in name if c.isalnum() or c in ("_", "-")).strip()
    if clean_name:
        candidate = DATA_DIR / "personas" / f"{clean_name}.json"
        if candidate.exists():
            return candidate, False

    # 6. Dedicated bot persona
    bot_path = DATA_DIR / "personas" / f"bot_{bot['id']}.json"
    if not bot_path.exists():
        example_path = DATA_DIR / "personas/customer_bot_example.json"
        seed_messages = []
        if example_path.exists():
            try:
                seed_messages = json.loads(example_path.read_text(encoding="utf-8")).get("engaging_messages", [])
            except Exception:
                pass
        if not seed_messages:
            seed_messages = [
                "Selam herkese! Gününüz nasıl geçiyor? Keyifler yerinde mi? 😊",
                "Grupta sessizlik var, kimler burada bakalım? Bir selam verin ☕",
                "Yeni bir gün, yeni fırsatlar! Sohbete katılmak isteyen DM atsın ✨",
                "Bu akşam özel bir yayın/etkinlik düşünüyoruz... Kimler katılır? 🎬",
                "Kendine güvenen sohbet arkadaşları arıyorum, DM e beklerim 💬",
                "Sorusu veya sohbet etmek istediği bir konu olan çekinmeden DM atabilir 📩",
                "VIP grubumuzdaki ayrıcalıkları merak edenler profilden veya DM den ulaşabilir 👑",
                "Otomasyon ve destek botumuz devrede: https://t.me/gawatbababot/ 🚀",
                "Gece kuşları burada mı? Uyumayanlar DM de toplanıyor 🦉",
                "Daha samimi bir sohbet için DM e bekliyorum, çekinmeyin 💋",
            ]
        new_doc = {
            "bot_id": bot["id"],
            "bot_name": bot.get("bot_name", f"Bot {bot['id']}"),
            "phone": bot.get("phone", ""),
            "created_at": datetime.utcnow().isoformat(),
            "engaging_messages": seed_messages,
        }
        bot_path.parent.mkdir(parents=True, exist_ok=True)
        bot_path.write_text(json.dumps(new_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return bot_path, False


@app.get("/api/bots/{bot_id}/ready-messages")
async def get_bot_ready_messages(
    bot_id: int,
    current_tenant: Dict[str, Any] = Depends(get_current_tenant),
) -> Dict[str, Any]:
    bot = await get_accessible_bot(bot_id, current_tenant)
    persona_path, is_baron = resolve_bot_persona_file(bot)
    try:
        data = read_message_bank(persona_path)
        data["bot_id"] = bot_id
        data["bot_name"] = bot.get("bot_name")
        data["is_baron"] = is_baron
        data["persona_file"] = persona_path.name
        return data
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        logger.error("Bot (%s) hazır mesaj bankası okunamadı: %s", bot_id, exc)
        raise HTTPException(status_code=503, detail="Hazır mesajlar okunamadı") from exc


@app.put("/api/bots/{bot_id}/ready-messages")
async def put_bot_ready_messages(
    bot_id: int,
    req: BaronMessagesRequest,
    current_tenant: Dict[str, Any] = Depends(get_current_tenant),
) -> Dict[str, Any]:
    require_tenant_role(current_tenant, "editor")
    bot = await get_accessible_bot(bot_id, current_tenant)
    persona_path, is_baron = resolve_bot_persona_file(bot)

    if is_baron:
        if not await db.is_super_admin(
            int(current_tenant["telegram_id"]), int(current_tenant["tenant_id"])
        ):
            raise HTTPException(status_code=403, detail="Baron mesajları için süper yönetici gerekli")

    try:
        res = save_message_bank(persona_path, req.messages, req.revision, require_dm_suffix=is_baron)
        # Sister persona files sync
        if persona_path.name == "gawatbaba.json":
            sister = persona_path.parent / "babagavat.json"
            if sister.exists():
                try:
                    s_doc = json.loads(sister.read_text(encoding="utf-8"))
                    s_doc["engaging_messages"] = res["messages"]
                    sister.write_text(json.dumps(s_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                except Exception:
                    pass
        elif persona_path.name == "yayincilaraniz.json":
            sister = persona_path.parent / "yayincilara.json"
            if sister.exists():
                try:
                    s_doc = json.loads(sister.read_text(encoding="utf-8"))
                    s_doc["engaging_messages"] = res["messages"]
                    sister.write_text(json.dumps(s_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                except Exception:
                    pass
        res["bot_id"] = bot_id
        res["bot_name"] = bot.get("bot_name")
        res["is_baron"] = is_baron
        res["persona_file"] = persona_path.name
        return res
    except MessageBankConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OSError as exc:
        logger.error("Bot (%s) hazır mesaj bankası kaydedilemedi: %s", bot_id, exc)
        raise HTTPException(status_code=503, detail="Hazır mesajlar kaydedilemedi") from exc


@app.get("/api/bots")
async def list_bots(current_tenant: Dict[str, Any] = Depends(get_current_tenant)) -> Dict[str, Any]:
    """List all userbots owned by the authenticated tenant"""
    bots = await db.get_tenant_bots(current_tenant["tenant_id"])
    for bot in bots:
        bot["dedicated_worker"] = bool(bot.get("phone") == os.getenv("GAVATCORE_SYSTEM_PHONE", ""))
    return {"success": True, "bots": bots}


@app.get("/api/dashboard")
async def get_dashboard(
    current_tenant: Dict[str, Any] = Depends(get_current_tenant)
) -> Dict[str, Any]:
    summary = await db.get_dashboard_summary(current_tenant["tenant_id"])
    if await db.is_super_admin(
        int(current_tenant.get("telegram_id") or 0), int(current_tenant["tenant_id"])
    ):
        try:
            with sqlite3.connect(f"file:{BARON_CAMPAIGN_DB}?mode=ro", uri=True) as connection:
                row = connection.execute(
                    """SELECT COALESCE(SUM(status='sent'),0), COALESCE(SUM(status='failed'),0)
                       FROM broadcast_deliveries WHERE created >= ?""",
                    (time.time() - 86400,),
                ).fetchone()
            summary["metrics"]["sent_24h"] += int(row[0] or 0)
            summary["metrics"]["failed_24h"] += int(row[1] or 0)
            summary["baron_automatic_included"] = True
        except sqlite3.Error:
            logger.warning(
                "Baron yayın istatistikleri alınamadı; yalnızca tenant işleri gösteriliyor"
            )
            summary["baron_automatic_included"] = False
    if behavioral_engine:
        try:
            b_stats = behavioral_engine.get_engine_stats()
            summary["behavioral"] = {
                "active": True,
                "total_profiles": b_stats.get("total_profiles", 0),
                "personality_distribution": b_stats.get("personality_distribution", {}),
                "engagement_distribution": b_stats.get("engagement_distribution", {}),
            }
        except Exception as _b_err:
            logger.warning("Behavioral summary attach warning: %s", _b_err)
    return {"success": True, **summary}


class QuickBehavioralAnalyzeRequest(BaseModel):
    user_id: Optional[int] = 12345
    messages: List[str]


@app.get("/api/behavioral/summary")
async def get_behavioral_summary(
    current_tenant: Dict[str, Any] = Depends(get_current_tenant)
) -> Dict[str, Any]:
    """Get behavioral engine operational summary & statistics for the panel"""
    if not behavioral_engine:
        return {"success": False, "error": "Behavioral Engine is offline"}
    stats = behavioral_engine.get_advanced_engine_stats()
    basic_stats = behavioral_engine.get_engine_stats()
    return {
        "success": True,
        "engine_version": "2.0.0",
        "stats": basic_stats,
        "advanced_stats": stats,
    }


@app.post("/api/behavioral/quick-analyze")
async def quick_behavioral_analyze(
    req: QuickBehavioralAnalyzeRequest, current_tenant: Dict[str, Any] = Depends(get_current_tenant)
) -> Dict[str, Any]:
    """Analyze messages and generate psychological & behavioral insights and recommendations"""
    if not behavioral_engine:
        return {"success": False, "error": "Behavioral Engine is offline"}
    user_id = req.user_id or 12345
    analysis = await behavioral_engine.analyze_user_behavior(req.messages, user_id)
    strategy = await behavioral_engine.create_personalized_strategy(analysis)
    methods = behavioral_engine.suggest_user_engagement_methods(analysis)
    return {
        "success": True,
        "analysis": analysis,
        "strategy": strategy,
        "engagement_methods": methods,
    }


@app.get("/api/bots/{bot_id}")
async def get_bot(
    bot_id: int, current_tenant: Dict[str, Any] = Depends(get_current_tenant)
) -> Dict[str, Any]:
    """Get single bot info with full details"""
    bot = await db.get_bot_by_id(bot_id, current_tenant["tenant_id"])
    if not bot:
        raise HTTPException(status_code=404, detail="Bot bulunamadı")
    bot.pop("session_string", None)
    return {"success": True, "bot": bot}


@app.delete("/api/bots/{bot_id}")
@app.post("/api/bots/{bot_id}/delete")
async def delete_bot(
    bot_id: int,
    current_tenant: Dict[str, Any] = Depends(get_current_tenant),
) -> Dict[str, Any]:
    """Permanently delete a bot from workspace and clean up its resources"""
    require_tenant_role(current_tenant, "admin")
    bot = await db.get_bot_by_id(bot_id, current_tenant["tenant_id"])
    if not bot:
        raise HTTPException(status_code=404, detail="Bot bulunamadı")
    if (
        bot.get("telegram_user_id")
        and await db.is_dedicated_account(
            int(bot["telegram_user_id"]), os.getenv("GAVATCORE_SYSTEM_PHONE", "")
        )
        and current_tenant.get("role") != "super_admin"
    ):
        raise HTTPException(status_code=403, detail="Sistem hesabı silinemez")
    deleted = await db.delete_bot(bot_id, current_tenant["tenant_id"])
    if not deleted:
        raise HTTPException(status_code=404, detail="Bot silinemedi")
    await db.record_audit_event(
        tenant_id=current_tenant["tenant_id"],
        category="bot",
        action="delete",
        summary=f"Bot silindi: {bot.get('bot_name')} ({bot.get('phone')})",
        actor_telegram_id=current_tenant.get("telegram_id"),
        actor_role=current_tenant.get("role"),
        target_type="bot",
        target_id=str(bot_id),
        metadata={"phone": bot.get("phone"), "bot_name": bot.get("bot_name")},
    )
    return {"success": True, "message": f"{bot.get('bot_name', 'Bot')} başarıyla kaldırıldı"}


@app.get("/api/bots/{bot_id}/automation")
async def get_bot_automation(
    bot_id: int, current_tenant: Dict[str, Any] = Depends(get_current_tenant)
) -> Dict[str, Any]:
    bot = await db.get_bot_by_id(bot_id, current_tenant["tenant_id"])
    if not bot:
        raise HTTPException(status_code=404, detail="Bot bulunamadı")
    return {
        "enabled": bool(bot.get("automation_enabled")),
        "paused": bool(bot.get("automation_paused")),
        "worker": await db.get_worker_status(bot_id),
    }


@app.post("/api/bots/{bot_id}/automation")
async def set_bot_automation(
    bot_id: int,
    req: BotAutomationRequest,
    current_tenant: Dict[str, Any] = Depends(get_current_tenant),
) -> Dict[str, Any]:
    require_tenant_role(current_tenant, "admin")
    bot = await db.get_bot_by_id(bot_id, current_tenant["tenant_id"])
    if not bot:
        raise HTTPException(status_code=404, detail="Bot bulunamadı")
    if req.enabled:
        if not bot.get("session_string") or not bot.get("telegram_user_id"):
            raise HTTPException(status_code=400, detail="Önce botun Telegram oturumunu bağlayın")
        if (
            not bot.get("is_active")
            or not bot.get("bot_sub_expires_at")
            or bot["bot_sub_expires_at"] <= datetime.utcnow().isoformat()
        ):
            raise HTTPException(status_code=402, detail="Aktif bot lisansı gerekli")
        if await db.is_dedicated_account(
            int(bot["telegram_user_id"]), os.getenv("GAVATCORE_SYSTEM_PHONE", "")
        ):
            raise HTTPException(
                status_code=409, detail="Asil Baron ayrı worker tarafından yönetiliyor"
            )
    await db.set_bot_automation(bot_id, current_tenant["tenant_id"], req.enabled)
    return {
        "success": True,
        "enabled": req.enabled,
        "message": "Worker durumu kısa süre içinde güncellenecek",
    }


@app.post("/api/bots/{bot_id}/pause")
async def set_bot_pause(
    bot_id: int,
    req: BotPauseRequest,
    current_tenant: Dict[str, Any] = Depends(get_current_tenant),
) -> Dict[str, Any]:
    require_tenant_role(current_tenant, "admin")
    bot = await db.get_bot_by_id(bot_id, current_tenant["tenant_id"])
    if not bot:
        raise HTTPException(status_code=404, detail="Bot bulunamadı")
    if not req.paused and (not bot.get("session_string") or not bot.get("telegram_user_id")):
        raise HTTPException(status_code=400, detail="Önce Telegram oturumunu bağlayın")
    if not req.paused and (
        not bot.get("bot_sub_expires_at")
        or bot["bot_sub_expires_at"] <= datetime.utcnow().isoformat()
    ):
        raise HTTPException(status_code=402, detail="Aktif bot lisansı gerekli")
    await db.set_bot_paused(bot_id, current_tenant["tenant_id"], req.paused)
    return {"success": True, "paused": req.paused, "message": "Mesajlaşma durumu güncellendi"}


@app.get("/api/bots/{bot_id}/groups")
async def get_bot_groups(
    bot_id: int, sync: bool = False, current_tenant: Dict[str, Any] = Depends(get_current_tenant)
) -> Dict[str, Any]:
    """
    Get groups for a bot. If sync=True, re-reads dialogs from Telegram session.
    """
    bot = await db.get_bot_by_id(bot_id, current_tenant["tenant_id"])
    if not bot:
        raise HTTPException(status_code=404, detail="Bot bulunamadı")

    if sync and bot.get("session_string"):
        require_tenant_role(current_tenant, "editor")
        try:
            client = TelegramClient(StringSession(bot["session_string"]), API_ID, API_HASH)
            await client.connect()
            if await client.is_user_authorized():
                await _fetch_and_sync_dialogs(client, bot_id)
            await client.disconnect()
        except Exception as e:
            logger.error(f"Error syncing groups for bot {bot_id}: {e}")

    groups = await db.get_bot_groups(bot_id)
    for group in groups:
        group["is_arayis_candidate"] = is_arayis_group(
            group.get("group_title", ""), group.get("group_username")
        )
    return {"success": True, "groups": groups}


@app.post("/api/bots/{bot_id}/groups/toggle")
async def toggle_group(
    bot_id: int,
    req: GroupToggleRequest,
    current_tenant: Dict[str, Any] = Depends(get_current_tenant),
) -> Dict[str, Any]:
    """Toggle whether auto-messages are sent to a specific group"""
    require_tenant_role(current_tenant, "editor")
    bot = await db.get_bot_by_id(bot_id, current_tenant["tenant_id"])
    if not bot:
        raise HTTPException(status_code=404, detail="Bot bulunamadı")
    groups = await db.get_bot_groups(bot_id)
    group = next((item for item in groups if item["id"] == req.group_id), None)
    if group is None:
        raise HTTPException(status_code=404, detail="Grup bulunamadı")
    if req.is_active and not group["can_send_messages"]:
        raise HTTPException(status_code=400, detail="Bu gruba mesaj gönderme yetkisi yok")
    try:
        await db.toggle_bot_group(bot_id, req.group_id, req.is_active)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"success": True, "message": "Grup durumu güncellendi"}


@app.get("/api/bots/{bot_id}/templates")
async def get_templates(
    bot_id: int, current_tenant: Dict[str, Any] = Depends(get_current_tenant)
) -> Dict[str, Any]:
    """Get group message templates"""
    bot = await db.get_bot_by_id(bot_id, current_tenant["tenant_id"])
    if not bot:
        raise HTTPException(status_code=404, detail="Bot bulunamadı")
    templates = await db.get_bot_templates(
        bot_id, int(current_tenant["tenant_id"]), int(current_tenant["telegram_id"])
    )
    return {"success": True, "templates": templates}


@app.post("/api/bots/{bot_id}/templates")
async def save_template(
    bot_id: int,
    req: TemplateSaveRequest,
    current_tenant: Dict[str, Any] = Depends(get_current_tenant),
) -> Dict[str, Any]:
    """Save or update a group message template"""
    require_tenant_role(current_tenant, "editor")
    bot = await db.get_bot_by_id(bot_id, current_tenant["tenant_id"])
    if not bot:
        raise HTTPException(status_code=404, detail="Bot bulunamadı")
    if not req.template_text.strip():
        raise HTTPException(status_code=400, detail="Şablon boş olamaz")
    try:
        template_id = await db.save_bot_template(
            bot_id=bot_id,
            tenant_id=int(current_tenant["tenant_id"]),
            owner_telegram_id=int(current_tenant["telegram_id"]),
            template_text=req.template_text.strip(),
            interval_minutes=req.interval_minutes,
            template_id=req.template_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"success": True, "template_id": template_id, "message": "Şablon kaydedildi"}


@app.delete("/api/bots/{bot_id}/templates/{template_id}")
async def delete_template(
    bot_id: int,
    template_id: int,
    current_tenant: Dict[str, Any] = Depends(get_current_tenant),
) -> Dict[str, Any]:
    require_tenant_role(current_tenant, "editor")
    if not await db.get_bot_by_id(bot_id, current_tenant["tenant_id"]):
        raise HTTPException(status_code=404, detail="Bot bulunamadı")
    if not await db.delete_bot_template(
        bot_id, int(current_tenant["tenant_id"]), int(current_tenant["telegram_id"]), template_id
    ):
        raise HTTPException(status_code=404, detail="Şablon bulunamadı")
    return {"success": True}


@app.get("/api/bots/{bot_id}/broadcasts")
async def list_broadcasts(
    bot_id: int,
    current_tenant: Dict[str, Any] = Depends(get_current_tenant),
) -> Dict[str, Any]:
    if not await db.get_bot_by_id(bot_id, current_tenant["tenant_id"]):
        raise HTTPException(status_code=404, detail="Bot bulunamadı")
    jobs = await db.list_broadcast_jobs(bot_id, int(current_tenant["tenant_id"]))
    return {"success": True, "jobs": jobs}


@app.post("/api/bots/{bot_id}/broadcasts")
async def create_broadcast(
    bot_id: int,
    req: BroadcastCreateRequest,
    current_tenant: Dict[str, Any] = Depends(get_current_tenant),
) -> Dict[str, Any]:
    """Queue a one-time broadcast to the bot's explicitly selected writable groups."""
    require_tenant_role(current_tenant, "editor")
    try:
        job_id = await db.create_broadcast_job(
            bot_id=bot_id,
            tenant_id=int(current_tenant["tenant_id"]),
            owner_telegram_id=int(current_tenant["telegram_id"]),
            template_id=req.template_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"success": True, "job_id": job_id, "message": "Toplu yayın kuyruğa alındı"}


@app.get("/api/accounts/{account_id}/dm-settings")
async def get_account_dm_settings_endpoint(
    account_id: int, current_tenant: Dict[str, Any] = Depends(get_current_tenant)
) -> Dict[str, Any]:
    account = await db.get_account(account_id)
    if not account or account["tenant_id"] != current_tenant["tenant_id"]:
        raise HTTPException(status_code=404, detail="Hesap bulunamadı")
    return {"success": True, "settings": await db.get_account_dm_settings(account_id)}


@app.post("/api/accounts/{account_id}/dm-settings")
async def update_account_dm_settings_endpoint(
    account_id: int,
    req: AccountDMSettingsRequest,
    current_tenant: Dict[str, Any] = Depends(get_current_tenant),
) -> Dict[str, Any]:
    require_tenant_role(current_tenant, "admin")
    account = await db.get_account(account_id)
    if not account or account["tenant_id"] != current_tenant["tenant_id"]:
        raise HTTPException(status_code=404, detail="Hesap bulunamadı")
    if req.invite_url and not (
        req.invite_url.startswith("https://t.me/") or req.invite_url.startswith("tg://")
    ):
        raise HTTPException(status_code=400, detail="Davet bağlantısı t.me veya tg:// olmalı")
    if req.first_reply_enabled and not (
        req.first_reply_text.strip() or req.welcome_message.strip() or req.services
    ):
        raise HTTPException(status_code=400, detail="İlk yanıt için mesaj veya hizmet girin")
    license_info = await db.get_account_license(account_id)
    if req.gpt_enabled and not license_info.get("gpt_addon_active"):
        raise HTTPException(status_code=400, detail="Bu hesapta AI eklentisi lisansı aktif değil")
    await db.update_account_dm_settings(account_id, current_tenant["tenant_id"], req.dict())
    await db.record_audit_event(
        tenant_id=current_tenant["tenant_id"],
        category="dm",
        action="account_dm.settings_updated",
        summary=f"Hesap #{account_id} DM/AI ayarları güncellendi",
        actor_telegram_id=current_tenant["telegram_id"],
        actor_role=current_tenant["role"],
        target_type="account",
        target_id=account_id,
        metadata={
            "is_enabled": req.is_enabled,
            "gpt_enabled": req.gpt_enabled,
            "tone": req.tone,
            "adult_mode_enabled": req.adult_mode_enabled,
        },
    )
    return {"success": True, "settings": await db.get_account_dm_settings(account_id)}


@app.post("/api/accounts/{account_id}/adult-verification")
async def set_account_adult_verification_endpoint(
    account_id: int,
    req: AdultVerificationRequest,
    current_tenant: Dict[str, Any] = Depends(get_current_tenant),
) -> Dict[str, Any]:
    require_tenant_role(current_tenant, "admin")
    account = await db.get_account(account_id)
    if not account or account["tenant_id"] != current_tenant["tenant_id"]:
        raise HTTPException(status_code=404, detail="Hesap bulunamadı")
    connection = await db.get_business_connection(req.connection_id)
    thread = await db.get_secretary_dm_thread(account_id, req.connection_id, req.chat_id)
    if not connection or connection["account_id"] != account_id or not thread:
        raise HTTPException(status_code=404, detail="Bu hesaba ait görüşme bulunamadı")
    updated = await db.update_thread_adult_state(
        account_id,
        req.connection_id,
        req.chat_id,
        verified=req.verified,
        opted_in=False if not req.verified else None,
    )
    await db.record_audit_event(
        tenant_id=current_tenant["tenant_id"],
        category="dm",
        action="account_dm.adult_verified",
        summary=f"Hesap #{account_id} görüşme yaş doğrulama durumu değişti",
        actor_telegram_id=current_tenant["telegram_id"],
        actor_role=current_tenant["role"],
        target_type="dm_thread",
        target_id=thread["id"],
        metadata={"verified": req.verified, "verification_note": req.verification_note},
    )
    return {"success": updated, "verified": req.verified}


@app.get("/api/bots/{bot_id}/dm-settings")
async def get_dm_settings(
    bot_id: int, current_tenant: Dict[str, Any] = Depends(get_current_tenant)
) -> Dict[str, Any]:
    """Get DM auto-reply settings"""
    bot = await db.get_bot_by_id(bot_id, current_tenant["tenant_id"])
    if not bot:
        raise HTTPException(status_code=404, detail="Bot bulunamadı")
    settings = await db.get_bot_dm_settings(bot_id)
    return {"success": True, "settings": settings}


@app.post("/api/bots/{bot_id}/dm-settings")
async def update_dm_settings(
    bot_id: int,
    req: DMSettingsRequest,
    current_tenant: Dict[str, Any] = Depends(get_current_tenant),
) -> Dict[str, Any]:
    """Update DM auto-reply settings and character persona"""
    require_tenant_role(current_tenant, "editor")
    bot = await db.get_bot_by_id(bot_id, current_tenant["tenant_id"])
    if not bot:
        raise HTTPException(status_code=404, detail="Bot bulunamadı")

    # Keep the paid GPT switch disabled without a valid add-on, but do not discard
    # unrelated DM settings submitted in the same form.
    now_iso = datetime.utcnow().isoformat()
    gpt_exp = bot.get("gpt_addon_expires_at")
    from core.trial_access import TrialAccess

    trial = await TrialAccess(db.db_path).status(bot_id, int(current_tenant["tenant_id"]))
    is_gpt_licensed = bool(gpt_exp and gpt_exp > now_iso) or trial["active"]
    effective_gpt_enabled = bool(req.gpt_enabled and is_gpt_licensed)
    gpt_warning = None
    if req.gpt_enabled and not is_gpt_licensed:
        gpt_warning = (
            "DM ayarları kaydedildi; AI eklentisi lisansı aktif olmadığı için "
            "GPT AI Motoru kapalı bırakıldı."
        )

    invite_url = req.invite_url.strip()
    if invite_url and not (
        invite_url.startswith("https://t.me/") or invite_url.startswith("tg://")
    ):
        raise HTTPException(status_code=400, detail="Grup davet bağlantısı t.me veya tg:// olmalı")
    services = [item.dict() for item in req.services]
    if len(req.rules) > 10 or any(
        len(rule.get("keywords", "")) > 240
        or len(rule.get("reply", "")) > 1000
        or not rule.get("keywords", "").strip()
        or not rule.get("reply", "").strip()
        for rule in req.rules
    ):
        raise HTTPException(
            status_code=400,
            detail="En fazla 10 anahtar kelime kuralı; her kuralda anahtar kelimeler ve yanıt gerekli",
        )
    if req.first_reply_enabled and not (req.first_reply_text.strip() or services or invite_url):
        raise HTTPException(
            status_code=400, detail="İlk DM yanıtı için mesaj, hizmet veya davet bağlantısı girin"
        )

    await db.update_bot_dm_settings(
        bot_id=bot_id,
        is_enabled=req.is_enabled,
        welcome_message=req.welcome_message,
        rules_json=json.dumps(req.rules, ensure_ascii=False),
        character_id=req.character_id,
        custom_prompt=req.custom_prompt.strip(),
        gpt_enabled=effective_gpt_enabled,
        first_reply_enabled=req.first_reply_enabled,
        first_reply_text=req.first_reply_text.strip(),
        services_json=json.dumps(services, ensure_ascii=False),
        invite_text=req.invite_text.strip(),
        invite_url=invite_url,
    )
    return {
        "success": True,
        "message": "DM ayarları kaydedildi",
        "warning": gpt_warning,
        "settings": await db.get_bot_dm_settings(bot_id),
    }


# ---------------- TELEGRAM STARS & BILLING ENDPOINTS ---------------- #


@app.get("/api/catalog")
async def get_public_catalog() -> Dict[str, Any]:
    """Public offer details; invoices still require tenant authorization."""
    return public_catalog()


@app.get("/api/bots/{bot_id}/trial")
async def get_trial(bot_id: int, current_tenant: Dict[str, Any] = Depends(get_current_tenant)):
    if not await db.get_bot_by_id(bot_id, current_tenant["tenant_id"]):
        raise HTTPException(status_code=404, detail="Bot bulunamadı")
    from core.trial_access import TrialAccess

    status = await TrialAccess(db.db_path).status(bot_id, int(current_tenant["tenant_id"]))
    status["intro_week_eligible"] = await db.intro_week_eligible(
        int(current_tenant["tenant_id"]), bot_id
    )
    return status


@app.post("/api/bots/{bot_id}/trial")
async def start_trial(bot_id: int, current_tenant: Dict[str, Any] = Depends(get_current_tenant)):
    require_tenant_role(current_tenant, "owner")
    from core.trial_access import TrialAccess

    try:
        return await TrialAccess(db.db_path).start(
            bot_id, int(current_tenant["tenant_id"]), int(current_tenant["telegram_id"])
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


async def require_billing_super_admin(
    current_tenant: Dict[str, Any] = Depends(get_current_tenant),
) -> Dict[str, Any]:
    """Financial mutations require the live DB super-admin role, not env fallbacks."""
    if not await db.is_super_admin(int(current_tenant["telegram_id"])):
        raise HTTPException(status_code=403, detail="Süper yönetici yetkisi gerekli")
    return current_tenant


class GrowthCampaignRequest(BaseModel):
    enabled: bool
    daily_goal: int = Field(default=5, ge=1, le=1000)
    interval_minutes: int = Field(default=240, ge=30, le=10080)
    daily_group_cap: int = Field(default=1, ge=1, le=48)
    start_hour: int = Field(default=0, ge=0, le=23)
    end_hour: int = Field(default=24, ge=1, le=24)


@app.get("/api/admin/growth")
async def growth_report(_admin: Dict[str, Any] = Depends(require_billing_super_admin)):
    report = await asyncio.to_thread(GrowthCampaign(db.db_path).report)
    from services.telegram.baron_campaign import effective_broadcast

    effective = effective_broadcast(load_baron_campaign())
    report["selected_groups"] = len(effective["groups"])
    report["broadcast_enabled"] = bool(effective["enabled"])
    report["runtime"] = read_baron_runtime()
    return report


@app.put("/api/admin/growth")
async def configure_growth(
    req: GrowthCampaignRequest, admin: Dict[str, Any] = Depends(require_billing_super_admin)
):
    try:
        settings = await asyncio.to_thread(GrowthCampaign(db.db_path).configure, **req.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    await db.record_audit_event(
        int(admin["tenant_id"]),
        "campaign",
        "growth.configured",
        "GavatCore satış kampanyası güncellendi",
        actor_telegram_id=int(admin["telegram_id"]),
        target_type="campaign",
        target_id="gavatcore",
        metadata=settings,
    )
    return {"success": True, "settings": settings}


@app.get("/api/billing/summary")
async def billing_summary(
    current_tenant: Dict[str, Any] = Depends(get_current_tenant)
) -> Dict[str, Any]:
    return await db.billing_summary(int(current_tenant["tenant_id"]))


@app.get("/api/admin/licenses/subscribers")
async def license_subscribers(
    _admin: Dict[str, Any] = Depends(require_billing_super_admin),
) -> Dict[str, Any]:
    return {"subscribers": await db.subscriber_list()}


@app.get("/api/admin/licenses/subscribers/{tenant_id}")
async def license_subscriber_detail(
    tenant_id: int,
    _admin: Dict[str, Any] = Depends(require_billing_super_admin),
) -> Dict[str, Any]:
    if not await db.get_workspace_profile(tenant_id):
        raise HTTPException(status_code=404, detail="Abone bulunamadı")
    return await db.billing_summary(tenant_id)


@app.post("/api/admin/licenses/credits")
async def grant_license_credits(
    req: CreditGrantRequest,
    admin: Dict[str, Any] = Depends(require_billing_super_admin),
) -> Dict[str, Any]:
    try:
        return await db.grant_credits(
            req.tenant_id, req.amount, int(admin["telegram_id"]), req.note, req.request_id
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/admin/licenses/extend")
async def manually_extend_license(
    req: LicenseExtensionRequest,
    admin: Dict[str, Any] = Depends(require_billing_super_admin),
) -> Dict[str, Any]:
    try:
        return await db.extend_license(
            req.tenant_id,
            req.bot_id,
            req.item_type,
            int(admin["telegram_id"]),
            req.note,
            req.request_id,
            "admin",
            days=req.days,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/admin/billing/refund-stars")
async def refund_license_stars_payment(
    req: StarsRefundRequest,
    admin: Dict[str, Any] = Depends(require_billing_super_admin),
) -> Dict[str, Any]:
    """Refund a verified Telegram Stars payment and reverse its license delta."""
    if not BOT_TOKEN:
        raise HTTPException(status_code=503, detail="Telegram ödeme botu yapılandırılmamış")

    async def telegram_api(method: str, **kwargs: Any) -> Any:
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                response = await client.post(
                    f"https://api.telegram.org/bot{BOT_TOKEN}/{method}",
                    json=kwargs,
                )
                data = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise RuntimeError("Telegram iade servisine ulaşılamadı") from exc
        if not data.get("ok"):
            raise RuntimeError(data.get("description", "Telegram iade isteğini reddetti"))
        return data.get("result", True)

    try:
        return await db.refund_stars_payment(
            req.telegram_payment_charge_id,
            req.reason,
            telegram_api,
            actor_telegram_id=int(admin["telegram_id"]),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/admin/billing/support")
async def list_payment_support(
    _admin: Dict[str, Any] = Depends(require_billing_super_admin),
) -> Dict[str, Any]:
    return {"tickets": await db.list_payment_support_tickets()}


@app.post("/api/admin/billing/support/{ticket_id}/reply")
async def reply_payment_support(
    ticket_id: int,
    req: PaymentSupportReplyRequest,
    admin: Dict[str, Any] = Depends(require_billing_super_admin),
) -> Dict[str, Any]:
    if not BOT_TOKEN:
        raise HTTPException(status_code=503, detail="Telegram ödeme botu yapılandırılmamış")
    try:
        ticket = await db.reserve_payment_support_reply(
            ticket_id,
            req.response,
            req.request_id,
            int(admin["telegram_id"]),
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except sqlite3.IntegrityError as exc:
        raise HTTPException(status_code=409, detail="İşlem kimliği daha önce kullanıldı") from exc
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.post(
                f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
                json={
                    "chat_id": ticket["telegram_user_id"],
                    "text": f"GavatCore ödeme desteği #{ticket_id}:\n{ticket['response']}",
                },
            )
            data = response.json()
            if not data.get("ok"):
                raise RuntimeError("Telegram destek yanıtını kabul etmedi")
    except (httpx.HTTPError, ValueError, RuntimeError) as exc:
        raise HTTPException(
            status_code=502,
            detail="Yanıtın gönderimi belirsiz; tekrar göndermeden önce Telegram kaydını inceleyin",
        ) from exc
    await db.mark_payment_support_replied(ticket_id, req.request_id)
    return {"success": True, "ticket_id": ticket_id}


@app.post("/api/billing/redeem-credits")
async def redeem_license_credits(
    req: CreditRedeemRequest,
    current_tenant: Dict[str, Any] = Depends(get_current_tenant),
) -> Dict[str, Any]:
    require_tenant_role(current_tenant, "admin")
    # Complimentary platform credits are not Telegram Stars and cannot be purchased here.
    credit_cost = int(STARS_PRICING[req.item_type]["amount"])
    try:
        return await db.extend_license(
            int(current_tenant["tenant_id"]),
            req.bot_id,
            req.item_type,
            int(current_tenant["telegram_id"]),
            "Platform kredisi ile 30 günlük lisans",
            req.request_id,
            "credit",
            credit_cost=credit_cost,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/billing/create-stars-invoice")
async def create_stars_invoice(
    req: InvoiceCreateRequest, current_tenant: Dict[str, Any] = Depends(get_current_tenant)
) -> Dict[str, Any]:
    """
    Generate Telegram Stars invoice link via Telegram Bot API createInvoiceLink (currency='XTR')
    """
    require_tenant_role(current_tenant, "admin")
    if not BOT_TOKEN:
        raise HTTPException(status_code=503, detail="Telegram ödeme botu yapılandırılmamış")
    if bool(req.bot_id) == bool(req.account_id):
        raise HTTPException(
            status_code=400,
            detail="Fatura için yalnızca bir bot_id veya account_id gönderilmelidir",
        )

    tenant_id = current_tenant["tenant_id"]
    bot_id = req.bot_id
    account_id = req.account_id
    bot = None
    account = None
    if bot_id:
        bot = await db.get_bot_by_id(bot_id, tenant_id)
        if not bot:
            raise HTTPException(status_code=404, detail="Bot bulunamadı")
        if bot.get("account_id"):
            account_id = bot["account_id"]
    elif account_id:
        account = await db.get_account(account_id)
        if not account or account["tenant_id"] != tenant_id:
            raise HTTPException(status_code=404, detail="Hesap bulunamadı")

    plan_info = STARS_PRICING.get(req.item_type)
    if not plan_info:
        raise HTTPException(status_code=400, detail="Geçersiz paket tipi")
    if req.item_type == "intro_week":
        raise HTTPException(
            status_code=400,
            detail="Ücretli başlangıç haftası satıştan kaldırıldı; uygun hesaplarda 7 günlük ücretsiz denemeyi başlatın",
        )

    payload = json.dumps(
        {
            "tenant_id": tenant_id,
            "bot_id": bot_id,
            "account_id": account_id,
            "item_type": req.item_type,
            "nonce": uuid.uuid4().hex[:12],
        }
    )

    # Record intent
    await db.record_payment_intent(
        tenant_id=tenant_id,
        bot_id=bot_id,
        item_type=req.item_type,
        stars_amount=int(plan_info["amount"]),
        invoice_payload=payload,
        payer_telegram_id=int(current_tenant["telegram_id"]),
        account_id=account_id,
    )

    # Call Telegram Bot API createInvoiceLink
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/createInvoiceLink"
    invoice_data = {
        "title": plan_info["title"],
        "description": plan_info["description"],
        "payload": payload,
        "currency": "XTR",  # Official currency code for Telegram Stars
        "prices": [{"label": plan_info["title"], "amount": plan_info["amount"]}],
    }

    try:
        async with httpx.AsyncClient() as client:
            resp = await client.post(url, json=invoice_data, timeout=10.0)
            data = resp.json()
            if not data.get("ok"):
                logger.error(f"Telegram createInvoiceLink error: {data}")
                raise HTTPException(
                    status_code=500,
                    detail=f"Fatura linki oluşturulamadı: {data.get('description', 'Bilinmeyen hata')}",
                )

            invoice_link = data["result"]
            return {
                "success": True,
                "invoice_link": invoice_link,
                "amount": plan_info["amount"],
                "currency": "XTR",
                "title": plan_info["title"],
                "payload": payload,
            }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Create invoice error: {e}")
        raise HTTPException(status_code=502, detail="Telegram ödeme servisine ulaşılamadı")


# ---------------- TELEGRAM BUSINESS & CREATOR API ---------------- #


@app.get("/api/accounts")
async def list_accounts(
    current_tenant: Dict[str, Any] = Depends(get_current_tenant)
) -> Dict[str, Any]:
    """List managed accounts, their DM carrier (userbot vs business), and licenses."""
    accounts = await db.get_accounts_by_tenant(current_tenant["tenant_id"])
    return {"success": True, "accounts": accounts}


@app.post("/api/accounts/switch-carrier")
async def switch_carrier(
    req: SwitchCarrierRequest, current_tenant: Dict[str, Any] = Depends(get_current_tenant)
) -> Dict[str, Any]:
    """Switch DM carrier between userbot and business for an account."""
    require_tenant_role(current_tenant, "owner")
    account = await db.get_account(req.account_id)
    if not account or account["tenant_id"] != current_tenant["tenant_id"]:
        raise HTTPException(status_code=404, detail="Hesap bulunamadı")
    success = await db.set_account_dm_carrier(req.account_id, req.carrier)
    return {"success": success, "carrier": req.carrier}


@app.post("/api/accounts/thread-state")
async def update_thread_state(
    req: ThreadStateRequest, current_tenant: Dict[str, Any] = Depends(get_current_tenant)
) -> Dict[str, Any]:
    """Pause or resume automated replies in a specific DM thread."""
    require_tenant_role(current_tenant, "editor")
    account = await db.get_account(req.account_id)
    if not account or account["tenant_id"] != current_tenant["tenant_id"]:
        raise HTTPException(status_code=404, detail="Hesap bulunamadı")
    await db.set_thread_pause_state(
        req.account_id,
        req.connection_id,
        req.chat_id,
        is_paused=req.is_paused,
        human_takeover=req.human_takeover,
    )
    return {"success": True, "is_paused": req.is_paused, "human_takeover": req.human_takeover}


@app.get("/api/creators/media")
async def get_creator_media(
    creator: Optional[str] = None, current_tenant: Dict[str, Any] = Depends(get_current_tenant)
) -> Dict[str, Any]:
    """List media assets uploaded by creators."""
    media = await db.list_creator_media(current_tenant["tenant_id"], creator_name=creator)
    return {"success": True, "media": media}


CREATOR_UPLOAD_DIR = os.path.join(
    str(DATA_DIR), "creator_uploads"
)
os.makedirs(CREATOR_UPLOAD_DIR, exist_ok=True)


@app.post("/api/creators/upload")
async def upload_creator_file(
    files: List[UploadFile] = File(...),
    creator: str = Form("general"),
    account_id: int = Form(...),
    current_tenant: Dict[str, Any] = Depends(get_current_tenant),
) -> Dict[str, Any]:
    """Upload up to 10 tenant-owned media or digital-delivery files."""
    require_tenant_role(current_tenant, "editor")
    account = await db.get_account(account_id)
    if not account or account["tenant_id"] != current_tenant["tenant_id"]:
        raise HTTPException(status_code=404, detail="Hesap bulunamadı")

    incoming_files = files or []
    if not incoming_files:
        raise HTTPException(status_code=400, detail="En az bir dosya seçilmelidir.")

    if len(incoming_files) > 10:
        raise HTTPException(
            status_code=400,
            detail="Telegram tek bir yayında en fazla 10 medya dosyasına izin verir.",
        )

    allowed_exts = {".jpg", ".jpeg", ".png", ".mp4", ".pdf", ".zip"}
    clean_creator = "".join(c for c in creator if c.isalnum() or c in "_-").strip() or "general"
    tenant_dir = os.path.join(
        CREATOR_UPLOAD_DIR, str(current_tenant["tenant_id"]), str(account_id), clean_creator
    )
    os.makedirs(tenant_dir, exist_ok=True)
    base_repo_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    uploaded_items = []
    has_photo = False
    has_video = False

    for f in incoming_files:
        filename = f.filename or "upload.bin"
        safe_filename = (
            "".join(c for c in filename if c.isalnum() or c in "._-").strip() or "upload.bin"
        )
        ext = os.path.splitext(safe_filename)[1].lower()
        if ext not in allowed_exts:
            raise HTTPException(
                status_code=400,
                detail=f"Desteklenmeyen dosya formatı ({ext} - {safe_filename}). JPG, JPEG, PNG, MP4, PDF veya ZIP yükleyebilirsiniz.",
            )

        file_media_type = "video" if ext == ".mp4" else "document" if ext in {".pdf", ".zip"} else "photo"
        if file_media_type == "photo":
            has_photo = True
        elif file_media_type == "video":
            has_video = True

        import uuid

        unique_name = f"{uuid.uuid4().hex[:8]}_{safe_filename}"
        file_path = os.path.join(tenant_dir, unique_name)

        total_size = 0
        with open(file_path, "wb") as buffer:
            while chunk := await f.read(1024 * 1024):
                total_size += len(chunk)
                if total_size > 50 * 1024 * 1024:
                    buffer.close()
                    if os.path.exists(file_path):
                        os.remove(file_path)
                    raise HTTPException(
                        status_code=413,
                        detail=f"{safe_filename} dosya boyutu 50 MB sınırını aşıyor.",
                    )
                buffer.write(chunk)

        rel_path = os.path.relpath(file_path, base_repo_dir)
        uploaded_items.append(
            {
                "storage_path": rel_path,
                "filename": safe_filename,
                "size_bytes": total_size,
                "media_type": file_media_type,
            }
        )

    if len(uploaded_items) > 1:
        overall_type = "bundle"
    elif uploaded_items[0]["media_type"] == "document":
        overall_type = "document"
    elif has_video:
        overall_type = "video"
    else:
        overall_type = "photo"

    storage_path_joined = ", ".join(item["storage_path"] for item in uploaded_items)

    return {
        "success": True,
        "files": uploaded_items,
        "storage_paths": [item["storage_path"] for item in uploaded_items],
        "storage_path": storage_path_joined,
        "filename": uploaded_items[0]["filename"]
        if len(uploaded_items) == 1
        else f"{len(uploaded_items)} dosya",
        "size_bytes": sum(item["size_bytes"] for item in uploaded_items),
        "media_type": overall_type,
        "total_files": len(uploaded_items),
    }


@app.post("/api/creators/media")
async def add_creator_media(
    req: CreatorMediaRequest, current_tenant: Dict[str, Any] = Depends(get_current_tenant)
) -> Dict[str, Any]:
    """Add new photo or video to creator catalog."""
    require_tenant_role(current_tenant, "editor")
    account = await db.get_account(req.account_id)
    if not account or account["tenant_id"] != current_tenant["tenant_id"]:
        raise HTTPException(status_code=404, detail="Hesap bulunamadı")
    from pathlib import Path

    account_dir = (
        Path(CREATOR_UPLOAD_DIR) / str(current_tenant["tenant_id"]) / str(req.account_id)
    ).resolve()
    repo_root = Path(__file__).resolve().parent.parent
    paths = [part.strip() for part in req.storage_path.split(",") if part.strip()]
    if not 1 <= len(paths) <= 10:
        raise HTTPException(status_code=400, detail="1–10 medya dosyası seçin")
    for part in paths:
        path = (
            (repo_root / part).resolve() if not Path(part).is_absolute() else Path(part).resolve()
        )
        if not path.is_relative_to(account_dir) or not path.is_file():
            raise HTTPException(
                status_code=400, detail="Medya bu satıcı hesabının yükleme alanında bulunamadı"
            )
    media_id = await db.create_creator_media(
        tenant_id=current_tenant["tenant_id"],
        account_id=req.account_id,
        creator_name=req.creator_name,
        media_type=req.media_type,
        title=req.title,
        description=req.description,
        storage_path=req.storage_path,
    )
    return {"success": True, "media_id": media_id}


@app.get("/api/shop/{store_slug}")
async def get_public_creator_store(store_slug: str, response: Response) -> Dict[str, Any]:
    from services.telegram.creator_store import CreatorStoreService
    response.headers["Cache-Control"] = "no-store"
    try:
        return await CreatorStoreService(db).public_store(store_slug)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/shop/{store_slug}/products/{product_id}/invoice")
async def create_creator_store_invoice(
    store_slug: str, product_id: int, req: ShopInvoiceRequest,
) -> Dict[str, str]:
    if not BOT_TOKEN:
        raise HTTPException(status_code=503, detail="Telegram MiniApp doğrulaması yapılandırılmamış")
    verified_user = verify_telegram_init_data(req.init_data, BOT_TOKEN)
    if not verified_user or isinstance(verified_user.get("id"), bool):
        raise HTTPException(status_code=401, detail="Telegram MiniApp kimliği doğrulanamadı")
    try:
        buyer_telegram_id = int(verified_user["id"])
    except (KeyError, TypeError, ValueError):
        raise HTTPException(status_code=401, detail="Telegram MiniApp kimliği doğrulanamadı") from None
    if buyer_telegram_id <= 0:
        raise HTTPException(status_code=401, detail="Telegram MiniApp kimliği doğrulanamadı")
    from services.telegram.creator_store import CreatorStoreService, StoreConfigurationError
    from services.telegram.seller_secretary import SellerSecretaryError
    try:
        return await CreatorStoreService(db).create_invoice(store_slug, product_id, buyer_telegram_id)
    except StoreConfigurationError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except SellerSecretaryError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        logger.error("Store invoice creation failed (order safely retained as pending)")
        raise HTTPException(status_code=502, detail="Telegram faturası oluşturulamadı; sipariş güvenli biçimde beklemede") from exc


@app.get("/api/shop/orders/{order_id}")
async def get_public_creator_shop_order(
    order_id: str, response: Response,
    access_token: str = Header(..., alias="X-Order-Access-Token", min_length=20, max_length=200),
) -> Dict[str, Any]:
    from services.telegram.creator_store import CreatorStoreService
    response.headers["Cache-Control"] = "no-store"
    try:
        return await CreatorStoreService(db).buyer_order(order_id, access_token)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Sipariş bulunamadı") from exc


@app.post("/api/shop/orders/history")
async def get_public_creator_shop_order_history(
    req: ShopOrderHistoryRequest, response: Response,
) -> Dict[str, Any]:
    if not BOT_TOKEN:
        raise HTTPException(status_code=503, detail="Telegram MiniApp doğrulaması yapılandırılmamış")
    verified_user = verify_telegram_init_data(req.init_data, BOT_TOKEN)
    if not verified_user or isinstance(verified_user.get("id"), bool):
        raise HTTPException(status_code=401, detail="Telegram MiniApp kimliği doğrulanamadı")
    try:
        buyer_telegram_id = int(verified_user["id"])
    except (KeyError, TypeError, ValueError):
        raise HTTPException(status_code=401, detail="Telegram MiniApp kimliği doğrulanamadı") from None
    if buyer_telegram_id <= 0:
        raise HTTPException(status_code=401, detail="Telegram MiniApp kimliği doğrulanamadı")
    response.headers["Cache-Control"] = "no-store"
    return {"success": True, "orders": await db.list_buyer_shop_orders(buyer_telegram_id)}



def _validate_store_public_field(value: str, field_name: str, *, allow_mailto: bool = False) -> str:
    text = value.strip()
    if any(ord(char) < 32 and char not in "\n\r\t" for char in text):
        raise HTTPException(status_code=400, detail=f"{field_name} geçersiz karakter içeriyor")
    lowered = text.casefold()
    if any(scheme in lowered for scheme in ("javascript:", "data:", "ftp:", "file:")):
        raise HTTPException(status_code=400, detail=f"{field_name} güvenli olmayan bağlantı içeriyor")
    for match in re.finditer(r"(?:https?://|mailto:)[^\s<>]+", text, flags=re.IGNORECASE):
        url = match.group(0).rstrip(".,;)")
        try:
            parsed = urlparse(url)
            hostname = parsed.hostname
        except ValueError:
            raise HTTPException(status_code=400, detail=f"{field_name} bağlantısı geçersiz") from None
        if parsed.scheme == "mailto" and allow_mailto:
            if not parsed.path or "@" not in parsed.path:
                raise HTTPException(status_code=400, detail=f"{field_name} e-posta bağlantısı geçersiz")
        elif parsed.scheme != "https" or not hostname or parsed.username or parsed.password:
            raise HTTPException(status_code=400, detail=f"{field_name} bağlantıları HTTPS olmalı")
    return text


@app.get("/api/creators/store")
async def get_creator_store_endpoint(
    account_id: int = Query(..., gt=0), current_tenant: Dict[str, Any] = Depends(get_current_tenant),
) -> Dict[str, Any]:
    require_tenant_role(current_tenant, "admin")
    account = await db.get_account(account_id)
    if not account or int(account["tenant_id"]) != int(current_tenant["tenant_id"]):
        raise HTTPException(status_code=404, detail="Satıcı hesabı bulunamadı")
    store = await db.get_store_for_account(int(current_tenant["tenant_id"]), account_id)
    if not store:
        return {"success": True, "store": None}
    return {"success": True, "store": {"slug": store["slug"], "display_name": store["display_name"],
                                        "description": store["description"],
                                        "support_contact": store["support_contact"],
                                        "refund_policy": store["refund_policy"], "terms_policy": store["terms_policy"],
                                        "is_active": bool(store["is_active"])}}


@app.post("/api/creators/store")
async def save_creator_store_endpoint(
    req: CreatorStoreRequest, current_tenant: Dict[str, Any] = Depends(get_current_tenant),
) -> Dict[str, Any]:
    require_tenant_role(current_tenant, "admin")
    account = await db.get_account(req.account_id)
    if not account or int(account["tenant_id"]) != int(current_tenant["tenant_id"]):
        raise HTTPException(status_code=404, detail="Satıcı hesabı bulunamadı")
    existing = await db.get_store_for_account(int(current_tenant["tenant_id"]), req.account_id)
    slug = existing["slug"] if existing else uuid.uuid4().hex
    support_contact = _validate_store_public_field(req.support_contact, "Destek iletişimi", allow_mailto=True)
    refund_policy = _validate_store_public_field(req.refund_policy, "İade politikası")
    terms_policy = _validate_store_public_field(req.terms_policy, "Koşullar")
    store = await db.save_creator_store(
        int(current_tenant["tenant_id"]), req.account_id, slug, req.display_name, req.description,
        req.is_active, support_contact=support_contact, refund_policy=refund_policy, terms_policy=terms_policy,
    )
    await db.record_audit_event(
        tenant_id=int(current_tenant["tenant_id"]), category="creator_store", action="store.configured",
        summary="Satıcı mağazası yapılandırıldı", actor_telegram_id=int(current_tenant["telegram_id"]),
        actor_role=current_tenant["role"], target_type="account", target_id=req.account_id,
        metadata={"is_active": bool(req.is_active)},
    )
    return {"success": True, "store": {"slug": store["slug"], "display_name": store["display_name"],
                                        "description": store["description"],
                                        "support_contact": store["support_contact"],
                                        "refund_policy": store["refund_policy"], "terms_policy": store["terms_policy"],
                                        "is_active": bool(store["is_active"])}}


@app.get("/api/creators/store/products")
async def get_creator_store_products_endpoint(
    account_id: int = Query(..., gt=0), current_tenant: Dict[str, Any] = Depends(get_current_tenant),
) -> Dict[str, Any]:
    require_tenant_role(current_tenant, "admin")
    account = await db.get_account(account_id)
    if not account or int(account["tenant_id"]) != int(current_tenant["tenant_id"]):
        raise HTTPException(status_code=404, detail="Satıcı hesabı bulunamadı")
    products = await db.get_creator_store_products(int(current_tenant["tenant_id"]), account_id)
    return {"success": True, "products": products}


@app.post("/api/creators/store/products")
async def save_creator_store_product_endpoint(
    req: CreatorStoreProductRequest, current_tenant: Dict[str, Any] = Depends(get_current_tenant),
) -> Dict[str, Any]:
    require_tenant_role(current_tenant, "admin")
    account = await db.get_account(req.account_id)
    if not account or int(account["tenant_id"]) != int(current_tenant["tenant_id"]):
        raise HTTPException(status_code=404, detail="Satıcı hesabı bulunamadı")
    files = [str(path).strip() for path in req.delivery_file_paths if str(path).strip()]
    if req.product_type == "digital":
        if req.vip_channel_id is not None or req.vip_duration_days is not None:
            raise HTTPException(status_code=400, detail="Dijital ürün VIP alanı içeremez")
        if not req.delivery_text.strip() and not files:
            raise HTTPException(status_code=400, detail="Dijital teslim için metin veya dosya gerekli")
    else:
        if not req.vip_channel_id or req.vip_duration_days != 30 or req.delivery_text.strip() or files:
            raise HTTPException(status_code=400, detail="VIP ürünü kanal ID'si ve sabit 30 günlük süre kullanmalı")
    if files:
        from services.telegram.creator_store import CreatorStoreService
        try:
            CreatorStoreService._validated_paths({"tenant_id": int(current_tenant["tenant_id"]),
                                                   "account_id": req.account_id,
                                                   "delivery_file_paths": files})
        except Exception as exc:
            raise HTTPException(status_code=400, detail="Dosyalar bu hesabın güvenli yükleme alanında olmalı") from exc
    try:
        product_id = await db.save_creator_store_product(
            tenant_id=int(current_tenant["tenant_id"]), account_id=req.account_id, product_id=req.product_id,
            title=req.title, description=req.description, product_type=req.product_type,
            stars_price=req.stars_price, delivery_text=req.delivery_text.strip(), file_paths=files,
            vip_channel_id=req.vip_channel_id, vip_duration_days=req.vip_duration_days,
            is_active=req.is_active, stock_quantity=req.stock_quantity,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"success": True, "product_id": product_id}


@app.get("/api/creators/store/orders")
async def get_creator_store_orders_endpoint(
    account_id: int = Query(..., gt=0), current_tenant: Dict[str, Any] = Depends(get_current_tenant),
) -> Dict[str, Any]:
    require_tenant_role(current_tenant, "admin")
    account = await db.get_account(account_id)
    if not account or int(account["tenant_id"]) != int(current_tenant["tenant_id"]):
        raise HTTPException(status_code=404, detail="Satıcı hesabı bulunamadı")
    return {"success": True, "orders": await db.list_shop_orders(int(current_tenant["tenant_id"]), account_id)}


@app.post("/api/creators/store/orders/{order_id}/refund")
async def refund_creator_store_order_endpoint(
    order_id: str, req: CreatorStoreRefundRequest,
    current_tenant: Dict[str, Any] = Depends(get_current_tenant),
) -> Dict[str, Any]:
    require_tenant_role(current_tenant, "admin")
    account = await db.get_account(req.account_id)
    if not account or int(account["tenant_id"]) != int(current_tenant["tenant_id"]):
        raise HTTPException(status_code=404, detail="Satıcı hesabı bulunamadı")
    from services.telegram.creator_store import CreatorStoreService
    from services.telegram.seller_secretary import SellerSecretaryError
    try:
        result = await CreatorStoreService(db).refund_order(
            int(current_tenant["tenant_id"]), req.account_id, order_id, req.reason,
        )
    except SellerSecretaryError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404 if "bulunamadı" in str(exc) else 409, detail=str(exc)) from exc
    except Exception as exc:
        logger.error("Store refund failed; order=%s", order_id)
        raise HTTPException(status_code=502, detail="Telegram iadesi tamamlanamadı; sipariş durumu korundu") from exc
    await db.record_audit_event(
        tenant_id=int(current_tenant["tenant_id"]), category="creator_store", action="order.refunded",
        summary="Mağaza siparişi iade edildi", actor_telegram_id=int(current_tenant["telegram_id"]),
        actor_role=current_tenant["role"], target_type="shop_order", target_id=order_id,
        metadata={"reason": req.reason[:500], "account_id": req.account_id},
    )
    return {"success": True, **result}


@app.get("/api/creators/offers")
async def list_creator_offers(
    seller: Optional[str] = None, current_tenant: Dict[str, Any] = Depends(get_current_tenant)
) -> Dict[str, Any]:
    """List this tenant's offers; legacy channel offers remain visible but cannot be republished."""
    offers = await db.get_creator_offers(current_tenant["tenant_id"], seller_name=seller)
    return {"success": True, "offers": offers}


@app.post("/api/creators/offers")
async def create_creator_offer_endpoint(
    req: CreatorOfferRequest, current_tenant: Dict[str, Any] = Depends(get_current_tenant)
) -> Dict[str, Any]:
    """Create a secretary-bot offer; delivery requires an explicit existing DM recipient."""
    require_tenant_role(current_tenant, "admin")
    from services.creators.catalog import CreatorCatalogService

    catalog = CreatorCatalogService(db)
    offer_id = await catalog.create_offer(
        tenant_id=current_tenant["tenant_id"],
        media_id=req.media_id,
        seller_name=req.seller_name,
        revenue_channel_id=0,
        revenue_channel_title="",
        stars_price=req.stars_price,
    )
    return {"success": True, "offer_id": offer_id, "published": False}


@app.post("/api/creators/offers/{offer_id}/publish")
async def publish_existing_offer_endpoint(
    offer_id: int,
    req: CreatorPublishRequest,
    current_tenant: Dict[str, Any] = Depends(get_current_tenant),
) -> Dict[str, Any]:
    """Send locked media through the seller's own Business secretary bot."""
    require_tenant_role(current_tenant, "admin")
    offers = await db.get_creator_offers(current_tenant["tenant_id"])
    target_offer = next((o for o in offers if o["id"] == offer_id), None)
    if not target_offer:
        raise HTTPException(status_code=404, detail="Teklif bulunamadı")

    from services.telegram.seller_secretary import SellerSecretaryError, SellerSecretaryService

    try:
        result = await SellerSecretaryService(db).publish(target_offer, req.chat_id, req.request_id)
        return {"success": True, **result}
    except SellerSecretaryError as err:
        raise HTTPException(status_code=400, detail=str(err))


@app.get("/api/creators/secretary-bots")
async def get_creator_secretary_bots(
    current_tenant: Dict[str, Any] = Depends(get_current_tenant)
) -> Dict[str, Any]:
    from services.telegram.seller_secretary import SellerSecretaryService

    service = SellerSecretaryService(db)
    accounts = await db.get_accounts_by_tenant(current_tenant["tenant_id"])
    return {
        "success": True,
        "bots": [
            {"account_name": a["account_name"], **await service.status(a["id"])} for a in accounts
        ],
    }


@app.post("/api/creators/secretary-bots/{account_id}/sync")
async def sync_creator_secretary_bot(
    account_id: int, current_tenant: Dict[str, Any] = Depends(get_current_tenant)
) -> Dict[str, Any]:
    require_tenant_role(current_tenant, "admin")
    account = await db.get_account(account_id)
    if not account or account["tenant_id"] != current_tenant["tenant_id"]:
        raise HTTPException(status_code=404, detail="Hesap bulunamadı")
    from services.telegram.seller_secretary import SellerSecretaryError, SellerSecretaryService

    try:
        return {"success": True, **await SellerSecretaryService(db).sync_transactions(account_id)}
    except SellerSecretaryError as err:
        raise HTTPException(status_code=400, detail=str(err))


@app.get("/api/creators/revenue")
async def get_creator_revenue(
    seller: str, account_id: int, current_tenant: Dict[str, Any] = Depends(get_current_tenant)
) -> Dict[str, Any]:
    """Reconcile sales for a creator."""
    from services.creators.revenue import CreatorRevenueService

    rev_service = CreatorRevenueService(db)
    account = await db.get_account(account_id)
    if not account or account["tenant_id"] != current_tenant["tenant_id"]:
        raise HTTPException(status_code=404, detail="Hesap bulunamadı")
    summary = await rev_service.get_seller_summary(seller, current_tenant["tenant_id"], account_id)
    return {"success": True, "revenue": summary}


@app.get("/api/logs/messages")
async def get_message_logs_endpoint(
    bot: Optional[str] = Query(None),
    chat_type: Optional[str] = Query(None),
    limit: int = Query(60, ge=1, le=200),
    current_tenant: Dict[str, Any] = Depends(get_current_tenant),
) -> Dict[str, Any]:
    """Retrieve message conversations and system log entries."""
    db_logs = await db.get_conversation_logs(
        tenant_id=current_tenant["tenant_id"], bot_key=bot, chat_type=chat_type, limit=limit
    )

    system_logs: List[Dict[str, str]] = []
    root_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    target_files = [
        os.path.join(root_dir, "logs", "bot_baron.log"),
        os.path.join(root_dir, "logs", "gpt_client.log"),
    ]
    for fp in target_files:
        if os.path.exists(fp):
            try:
                with open(fp, "r", encoding="utf-8", errors="ignore") as f:
                    lines = [ln.strip() for ln in f.readlines() if ln.strip()]
                    for ln in lines[-25:]:
                        system_logs.append({"source": os.path.basename(fp), "line": ln})
            except Exception:
                pass

    return {"success": True, "logs": db_logs, "system_logs": system_logs[-40:]}


# ─────────────────────────────────────────────────────────────────────────── #
# AI TRIGGER ENGINE ENDPOINTS                                                 #
# ─────────────────────────────────────────────────────────────────────────── #

try:
    from ai_reactor.trigger_engine import AITriggerEngine

    _trigger_engine = AITriggerEngine()
    _trigger_engine_available = True
except Exception as _trigger_import_err:
    logger.warning("AI Trigger Engine could not be loaded: %s", _trigger_import_err)
    _trigger_engine = None  # type: ignore[assignment]
    _trigger_engine_available = False


class TriggerAnalyzeRequest(BaseModel):
    user_id: str = Field(min_length=1, max_length=200)
    message: str = Field(min_length=1, max_length=4096)
    context: dict = Field(default_factory=dict)


class TriggerTokenRequest(BaseModel):
    user_id: str = Field(min_length=1, max_length=200)
    tokens: int = Field(ge=1, le=100_000)
    transaction_type: Literal["purchase", "spend"]


@app.get("/api/trigger/stats/{user_id}")
async def get_trigger_stats(
    user_id: str,
    current_tenant: dict = Depends(get_current_tenant),
) -> dict[str, Any]:
    """Return AI Trigger Engine token profile for a user (tenant-scoped)."""
    if not _trigger_engine_available or _trigger_engine is None:
        raise HTTPException(status_code=503, detail="AI Trigger Engine kullanılamıyor")
    # Namespace user_id by tenant so profiles don't leak across tenants
    scoped_id = f"{current_tenant['tenant_id']}:{user_id}"
    stats = _trigger_engine.get_user_stats(scoped_id)
    if "error" in stats:
        # Create a fresh profile on first access instead of 404
        _trigger_engine._get_or_create_profile(scoped_id)
        stats = _trigger_engine.get_user_stats(scoped_id)
    return {"success": True, "user_id": user_id, "stats": stats}


@app.post("/api/trigger/token")
async def update_trigger_token(
    req: TriggerTokenRequest,
    current_tenant: dict = Depends(get_current_tenant),
) -> dict[str, Any]:
    """Record a token purchase or spend for a user in the AI Trigger Engine."""
    require_tenant_role(current_tenant, "admin")
    if not _trigger_engine_available or _trigger_engine is None:
        raise HTTPException(status_code=503, detail="AI Trigger Engine kullanılamıyor")
    scoped_id = f"{current_tenant['tenant_id']}:{req.user_id}"
    await _trigger_engine.update_token_balance(scoped_id, req.tokens, req.transaction_type)
    stats = _trigger_engine.get_user_stats(scoped_id)
    return {"success": True, "user_id": req.user_id, "stats": stats}


@app.post("/api/trigger/analyze")
async def trigger_analyze_message(
    req: TriggerAnalyzeRequest,
    current_tenant: dict = Depends(get_current_tenant),
) -> dict[str, Any]:
    """
    Run AI Trigger Engine mood analysis on a message and return
    the detected mood, triggers and response strategy.
    """
    if not _trigger_engine_available or _trigger_engine is None:
        raise HTTPException(status_code=503, detail="AI Trigger Engine kullanılamıyor")
    scoped_id = f"{current_tenant['tenant_id']}:{req.user_id}"
    result = await _trigger_engine.process_message(scoped_id, req.message, req.context)
    return {"success": True, "user_id": req.user_id, "result": result}


@app.get("/api/trigger/engine-status")
async def get_trigger_engine_status(
    current_tenant: dict = Depends(get_current_tenant),
) -> dict[str, Any]:
    """Return AI Trigger Engine health and global profile count."""
    if not _trigger_engine_available or _trigger_engine is None:
        return {"success": True, "available": False, "profile_count": 0, "mood_states": []}
    from ai_reactor.trigger_engine import MoodState

    tenant_prefix = f"{current_tenant['tenant_id']}:"
    tenant_profiles = {
        k: v for k, v in _trigger_engine.user_profiles.items() if k.startswith(tenant_prefix)
    }
    mood_counts: dict[str, int] = {}
    for uid in tenant_profiles:
        history = _trigger_engine.mood_history.get(uid, [])
        if history:
            last_mood = history[-1][0].value
            mood_counts[last_mood] = mood_counts.get(last_mood, 0) + 1
    return {
        "success": True,
        "available": True,
        "profile_count": len(tenant_profiles),
        "mood_distribution": mood_counts,
        "mood_states": [m.value for m in MoodState],
    }


# ─────────────────────────────────────────────────────────────────────────── #
# PERSONA SYNC ENDPOINT                                                       #
# Mirrors the update_persona_files() logic from setup_yayincilara_auth.py    #
# so the miniapp onboarding flow can keep persona JSON files in sync.        #
# ─────────────────────────────────────────────────────────────────────────── #


class PersonaSyncRequest(BaseModel):
    bot_id: int = Field(gt=0)
    username: str = Field(min_length=1, max_length=64)
    first_name: str = Field(default="", max_length=64)
    last_name: str = Field(default="", max_length=64)
    phone: str = Field(default="", max_length=32)


@app.post("/api/bots/{bot_id}/sync-persona")
async def sync_bot_persona(
    bot_id: int,
    req: PersonaSyncRequest,
    current_tenant: dict = Depends(get_current_tenant),
) -> dict[str, Any]:
    """
    After a successful bot onboarding, synchronise the persona JSON files
    (data/personas/, data/profiles/) with the real Telegram account metadata.

    Equivalent to setup_yayincilara_auth.update_persona_files() but
    accessible from the miniapp without terminal access.
    """
    require_tenant_role(current_tenant, "admin")
    if bot_id != req.bot_id:
        raise HTTPException(status_code=400, detail="bot_id uyuşmuyor")

    clean_username = req.username.lstrip("@")

    candidate_paths = [
        str(DATA_DIR / "personas" / f"{clean_username}.json"),
        str(DATA_DIR / "profiles" / f"{clean_username}.json"),
    ]

    # Special persona mapping for known personas (e.g. Yayıncı Lara, Baron)
    if "yayinci" in clean_username.lower() or "lara" in clean_username.lower():
        candidate_paths.extend(
            [
                str(DATA_DIR / "personas" / "yayincilara.json"),
                str(DATA_DIR / "personas" / "yayincilaraniz.json"),
                str(DATA_DIR / "profiles" / "yayincilaraniz.json"),
                str(DATA_DIR / "profiles" / "baron.json"),
            ]
        )

    # De-duplicate while preserving order
    seen_paths = set()
    unique_candidates = []
    for cp in candidate_paths:
        if cp not in seen_paths:
            seen_paths.add(cp)
            unique_candidates.append(cp)

    updated: list[str] = []
    skipped: list[str] = []
    errors: list[str] = []

    for fpath in unique_candidates:
        if not os.path.exists(fpath):
            skipped.append(os.path.basename(fpath))
            continue
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                data = json.load(f)

            data["username"] = clean_username
            data["telegram_handle"] = f"@{clean_username}"
            data["telegram_username"] = clean_username
            if req.phone:
                data["phone"] = req.phone
            if req.first_name:
                data["telegram_first_name"] = req.first_name
            if req.last_name:
                data["telegram_last_name"] = req.last_name

            with open(fpath, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)

            updated.append(os.path.basename(fpath))
        except Exception as exc:
            errors.append(f"{os.path.basename(fpath)}: {exc}")

    return {
        "success": not errors,
        "updated": updated,
        "skipped": skipped,
        "errors": errors,
    }


# Serve MiniApp static assets
WEB_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "miniapp"
)
os.makedirs(WEB_DIR, exist_ok=True)


@app.get("/miniapp")
@app.get("/miniapp/")
@app.get("/miniapp/index.html")
async def serve_miniapp_index() -> FileResponse:
    index_file = os.path.join(WEB_DIR, "index.html")
    response = FileResponse(index_file)
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response


from apis.dating_pilot import create_dating_router

app.include_router(create_dating_router(verify_telegram_init_data, BOT_TOKEN, Path(DATA_DIR)))

app.mount("/miniapp", StaticFiles(directory=WEB_DIR, html=True), name="miniapp")

from fastapi.responses import RedirectResponse


@app.get("/")
async def root() -> Any:
    return RedirectResponse(url="/miniapp/")
