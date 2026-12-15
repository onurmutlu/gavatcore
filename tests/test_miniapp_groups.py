import pytest
import aiosqlite
import hashlib
import hmac
import json
import sqlite3
import time
from fastapi import HTTPException
from types import SimpleNamespace
from urllib.parse import urlencode

from apis import miniapp_api
from apis.miniapp_api import is_arayis_group
from core.tenant_models import TenantDatabase
from services.telegram import baron_campaign
from services.telegram.asil_baron import panel_state


@pytest.mark.parametrize(
    ("title", "username", "expected"),
    [
        ("İstanbul Arayış", None, True),
        ("Yeni Tanışma", None, True),
        ("Buluşma", "arayis_sohbet", True),
        ("Python geliştiricileri", "python_tr", False),
    ],
)
def test_arayis_group_suggestion(title, username, expected):
    assert is_arayis_group(title, username) is expected


def test_baron_interval_is_configurable_above_fixed_floor():
    payload = {
        "announcements_enabled": True,
        "group_ids": [-1001],
        "reply_mode": "hybrid",
        "tone": "professional",
        "humanizer_enabled": True,
    }
    assert miniapp_api.BaronPanelRequest(**payload, interval_minutes=6).interval_minutes == 6
    assert miniapp_api.BaronPanelRequest(**payload, interval_minutes=8).interval_minutes == 8
    assert miniapp_api.BaronPanelRequest(**payload, interval_minutes=15).interval_minutes == 15
    assert miniapp_api.BaronPanelRequest(**payload, interval_minutes=137).interval_minutes == 137
    with pytest.raises(Exception):
        miniapp_api.BaronPanelRequest(**payload, interval_minutes=5)


@pytest.mark.asyncio
@pytest.mark.parametrize("init_data", ['{"id": 123, "first_name": "Admin"}', "demo"])
async def test_auth_rejects_unverified_inputs(monkeypatch, init_data):
    monkeypatch.setattr(miniapp_api, "BOT_TOKEN", "test-token")
    monkeypatch.setattr(miniapp_api, "JWT_SECRET", "test-secret")
    request = miniapp_api.TelegramAuthRequest(init_data=init_data)
    with pytest.raises(HTTPException) as error:
        await miniapp_api.authenticate_telegram(request)
    assert error.value.status_code == 400


@pytest.mark.asyncio
@pytest.mark.parametrize("admin_secret", ["", "gavatcore2026"])
async def test_web_admin_login_rejects_weak_credentials_through_cloudflare(monkeypatch, admin_secret):
    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)
    monkeypatch.setattr(miniapp_api, "JWT_SECRET", "test-secret")
    monkeypatch.setattr(miniapp_api, "BOT_TOKEN", "")
    request = miniapp_api.Request(
        {
            "type": "http",
            "method": "POST",
            "scheme": "https",
            "path": "/api/auth/web-admin-login",
            "raw_path": b"/api/auth/web-admin-login",
            "query_string": b"",
            "headers": [(b"cf-connecting-ip", b"203.0.113.10")],
            "client": ("127.0.0.1", 12345),
            "server": ("127.0.0.1", 8765),
            "http_version": "1.1",
        }
    )

    with pytest.raises(HTTPException) as error:
        await miniapp_api.authenticate_web_admin(
            miniapp_api.WebAdminLoginRequest(admin_secret=admin_secret), request
        )

    assert error.value.status_code == 401


def test_telegram_init_data_requires_valid_recent_signature():
    token = "test-token"
    values = {"auth_date": str(int(time.time())), "user": json.dumps({"id": 123})}
    data_check = "\n".join(f"{key}={value}" for key, value in sorted(values.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    values["hash"] = hmac.new(secret, data_check.encode(), hashlib.sha256).hexdigest()
    assert miniapp_api.verify_telegram_init_data(urlencode(values), token)["id"] == 123

    values["auth_date"] = "1"
    assert miniapp_api.verify_telegram_init_data(urlencode(values), token) is None


def test_telegram_web_login_requires_valid_recent_signature():
    token = "test-bot-token"
    auth = {"id": 123, "first_name": "Asil", "username": "SiyahKare", "auth_date": int(time.time())}
    check_string = "\n".join(f"{key}={value}" for key, value in sorted(auth.items()))
    secret = hashlib.sha256(token.encode()).digest()
    auth["hash"] = hmac.new(secret, check_string.encode(), hashlib.sha256).hexdigest()
    assert miniapp_api.verify_telegram_web_login(auth, token)["id"] == 123
    assert miniapp_api.verify_telegram_web_login({**auth, "id": 456}, token) is None
    assert miniapp_api.verify_telegram_web_login(auth, "other-token") is None
    assert miniapp_api.verify_telegram_web_login({**auth, "auth_date": 1}, token) is None


def test_telegram_profile_photo_only_accepts_telegram_https_hosts():
    assert miniapp_api.telegram_photo_url({"photo_url": "https://t.me/i/userpic/320/baron.jpg"})
    assert miniapp_api.telegram_photo_url({"photo_url": "https://cdn4.telesco.pe/file/photo.jpg"})
    assert miniapp_api.telegram_photo_url({"photo_url": "https://t.me.attacker.example/photo.jpg"}) is None
    assert miniapp_api.telegram_photo_url({"photo_url": "http://t.me/photo.jpg"}) is None


def test_bot_persona_uses_configured_data_directory(tmp_path, monkeypatch):
    persona_dir = tmp_path / "personas"
    persona_dir.mkdir()
    expected = persona_dir / "yayincilaraniz.json"
    expected.touch()
    monkeypatch.setattr(miniapp_api, "DATA_DIR", tmp_path)

    path, is_baron = miniapp_api.resolve_bot_persona_file(
        {"phone": "+15157448533", "bot_name": "Lara", "id": 1}
    )

    assert path == expected
    assert is_baron is False


@pytest.mark.asyncio
async def test_profile_is_refreshed_and_bound_to_authenticated_tenant(tmp_path, monkeypatch):
    database = TenantDatabase(str(tmp_path / "profiles.db"))
    await database.initialize()
    original = await database.get_or_create_tenant(123, "oldname", "Baron")
    updated = await database.get_or_create_tenant(
        123, "newname", "Baron", "💎💠", "https://t.me/i/userpic/320/baron.jpg"
    )
    assert updated["username"] == "newname"
    assert updated["last_name"] == "💎💠"
    assert updated["photo_url"] == "https://t.me/i/userpic/320/baron.jpg"
    monkeypatch.setattr(miniapp_api, "db", database)
    response = await miniapp_api.authenticated_profile({"tenant_id": original["id"], "telegram_id": 123, "role": "owner"})
    assert response["user"]["photo_url"] == updated["photo_url"]
    with pytest.raises(HTTPException):
        await miniapp_api.authenticated_profile({"tenant_id": original["id"], "telegram_id": 456})


@pytest.mark.asyncio
async def test_existing_tenant_database_adds_photo_without_losing_profile(tmp_path):
    path = str(tmp_path / "existing.db")
    async with aiosqlite.connect(path) as connection:
        await connection.execute(
            "CREATE TABLE tenants (id INTEGER PRIMARY KEY, telegram_id INTEGER UNIQUE, username TEXT, first_name TEXT, last_name TEXT, role TEXT, created_at TEXT)"
        )
        await connection.execute(
            "INSERT INTO tenants VALUES (1, 123, 'baron', 'Baron', NULL, 'super_admin', '2026-01-01')"
        )
        await connection.commit()
    database = TenantDatabase(path)
    await database.initialize()
    tenant = await database.get_or_create_tenant(123, photo_url="https://t.me/i/userpic/320/baron.jpg")
    assert tenant["role"] == "super_admin"
    assert tenant["first_name"] == "Baron"
    assert tenant["photo_url"] == "https://t.me/i/userpic/320/baron.jpg"


@pytest.mark.asyncio
async def test_group_sync_includes_joined_groups_not_broadcast_channels(monkeypatch):
    captured = []

    class FakeDatabase:
        async def sync_bot_groups(self, bot_id, groups):
            captured.extend(groups)

    class FakeClient:
        async def iter_dialogs(self):
            yield SimpleNamespace(
                is_group=True,
                is_channel=False,
                id=-100123,
                name="Arayış Sohbet",
                entity=SimpleNamespace(username="arayis", participants_count=50, banned_rights=None, default_banned_rights=None, creator=False, admin_rights=None),
            )
            yield SimpleNamespace(is_group=False, is_channel=True)

    monkeypatch.setattr(miniapp_api, "db", FakeDatabase())
    groups = await miniapp_api._fetch_and_sync_dialogs(FakeClient(), 1)
    assert len(groups) == len(captured) == 1
    assert groups[0]["telegram_group_id"] == -100123


@pytest.mark.asyncio
async def test_newly_discovered_groups_are_not_selected_automatically(tmp_path):
    db = TenantDatabase(str(tmp_path / "miniapp.db"))
    await db.initialize()
    await db.sync_bot_groups(
        1,
        [{
            "telegram_group_id": -100123,
            "group_title": "Arayış Sohbet",
            "group_username": "arayissohbet",
            "can_send_messages": True,
        }],
    )
    groups = await db.get_bot_groups(1)
    assert len(groups) == 1
    assert groups[0]["is_active"] == 0

    await db.toggle_bot_group(1, groups[0]["id"], True)
    groups = await db.get_bot_groups(1)
    assert groups[0]["is_active"] == 1

    await db.sync_bot_groups(1, [{
        "telegram_group_id": -100123,
        "group_title": "Arayış Sohbet",
        "can_send_messages": False,
    }])
    groups = await db.get_bot_groups(1)
    assert groups[0]["is_active"] == 0
    assert groups[0]["can_send_messages"] == 0

    await db.toggle_bot_group(1, groups[0]["id"], True)
    assert (await db.get_bot_groups(1))[0]["is_active"] == 0

    await db.sync_bot_groups(1, [{
        "telegram_group_id": -100123,
        "group_title": "Arayış Sohbet",
        "can_send_messages": True,
    }])
    assert (await db.get_bot_groups(1))[0]["is_active"] == 0


def test_panel_settings_drive_only_confirmed_campaign_groups(tmp_path, monkeypatch):
    monkeypatch.setattr(baron_campaign, "BOT_DB", tmp_path / "isolated-bots.sqlite")
    monkeypatch.setattr(baron_campaign, "is_dedicated_account_paused", lambda: False)
    monkeypatch.setattr(panel_state, "SETTINGS_PATH", tmp_path / "settings.json")
    config = baron_campaign.load_config()
    approved = config["broadcast"]["groups"][0]["id"]
    monkeypatch.setattr(baron_campaign, "selected_writable_arayis_groups", lambda: {approved})
    panel_state.update_panel_settings({
        "announcements_enabled": True,
        "group_ids": [approved, -1009999999999],
        "interval_seconds": 3600,
    })
    effective = baron_campaign.effective_broadcast(config)
    assert [group["id"] for group in effective["groups"]] == [approved]
    assert effective["interval_seconds"] == 3600
    assert effective["use_persona_messages"] is True
    assert len(effective["messages"]) >= 150
    assert all("DM" in message for message in effective["messages"])

    panel_state.update_panel_settings({"announcements_enabled": False})
    assert baron_campaign.effective_broadcast(config)["enabled"] is False


def test_campaign_reads_only_selected_writable_arayis_groups(tmp_path, monkeypatch):
    database = tmp_path / "panel.db"
    with sqlite3.connect(database) as connection:
        connection.executescript("""
            CREATE TABLE tenant_bots(id INTEGER PRIMARY KEY, phone TEXT, is_active INTEGER, session_string TEXT);
            CREATE TABLE tenant_bot_groups(bot_id INTEGER, telegram_group_id INTEGER,
                group_title TEXT, group_username TEXT, is_active INTEGER, can_send_messages INTEGER);
            INSERT INTO tenant_bots VALUES(1, '+905325566496', 1, 'session');
            INSERT INTO tenant_bot_groups VALUES(1,-1001,'Arayış Sohbet','',1,1);
            INSERT INTO tenant_bot_groups VALUES(1,-1002,'Arayış kapalı','',1,0);
            INSERT INTO tenant_bot_groups VALUES(1,-1003,'Arayış seçilmemiş','',0,1);
            INSERT INTO tenant_bot_groups VALUES(1,-1004,'Python geliştiricileri','',1,1);
        """)
    monkeypatch.setattr(baron_campaign, "BOT_DB", database)
    monkeypatch.setenv("GAVATCORE_SYSTEM_PHONE", "+905325566496")
    assert baron_campaign.selected_writable_arayis_groups() == {-1001}


def test_legacy_campaign_is_off_until_admin_selects_groups(tmp_path, monkeypatch):
    monkeypatch.setattr(panel_state, "SETTINGS_PATH", tmp_path / "missing.json")
    config = baron_campaign.load_config()
    assert config["broadcast"]["enabled"] is True
    effective = baron_campaign.effective_broadcast(config)
    assert effective["enabled"] is False
    assert effective["groups"] == []


@pytest.mark.asyncio
async def test_admin_catalog_falls_back_to_connected_baron_groups(tmp_path, monkeypatch):
    monkeypatch.setattr(panel_state, "GROUPS_PATH", tmp_path / "missing.json")
    monkeypatch.setenv("GAVATCORE_SYSTEM_PHONE", "+905325566496")

    class FakeDatabase:
        async def get_tenant_bots(self, tenant_id):
            assert tenant_id == 1
            return [{"id": 7, "phone": "+905325566496", "has_session": True}]

        async def get_bot_groups(self, bot_id):
            assert bot_id == 7
            return [{"telegram_group_id": -100123, "group_title": "Arayış Sohbet",
                     "group_username": "arayis", "can_send_messages": 1}]

    monkeypatch.setattr(miniapp_api, "db", FakeDatabase())
    groups = await miniapp_api.baron_group_catalog(1)
    assert groups == [{"id": -100123, "title": "Arayış Sohbet",
                       "username": "arayis", "can_send_messages": True}]


def test_panel_message_shuffle_uses_every_message_before_repeating():
    messages = ["one", "two", "three", "four"]
    sequence = [baron_campaign.select_message(messages, -1001, cursor) for cursor in range(12)]
    first_cycle = sequence[:4]
    assert set(first_cycle) == set(messages)
    assert all(set(sequence[index:index + 4]) == set(messages) for index in (0, 4, 8))
    assert sequence[3] != sequence[4]
    assert sequence[7] != sequence[8]


@pytest.mark.asyncio
async def test_baron_catalog_lists_joined_groups_only(tmp_path, monkeypatch):
    monkeypatch.setattr(panel_state, "GROUPS_PATH", tmp_path / "groups.json")

    class FakeClient:
        async def iter_dialogs(self):
            yield SimpleNamespace(
                is_group=True,
                id=-1001,
                name="Arayış Sohbet",
                entity=SimpleNamespace(username="arayis", creator=True, admin_rights=None, banned_rights=None, default_banned_rights=None),
            )
            yield SimpleNamespace(is_group=False, id=-1002)

    await baron_campaign.refresh_group_catalog(FakeClient())
    groups = panel_state.read_group_catalog()
    assert len(groups) == 1
    assert groups[0]["id"] == -1001
    assert groups[0]["can_send_messages"] is True


@pytest.mark.asyncio
async def test_baron_panel_save_requires_confirmed_group(tmp_path, monkeypatch):
    monkeypatch.setattr(panel_state, "SETTINGS_PATH", tmp_path / "settings.json")
    monkeypatch.setattr(panel_state, "GROUPS_PATH", tmp_path / "groups.json")
    approved = -1001
    panel_state.save_group_catalog([
        {"id": approved, "title": "İzinli", "can_send_messages": True},
        {"id": -1002, "title": "İzinsiz", "can_send_messages": True},
    ])
    monkeypatch.setattr(
        miniapp_api,
        "load_baron_campaign",
        lambda: {"broadcast": {"groups": [{"id": approved, "permission_confirmed": True}]}},
    )

    request = miniapp_api.BaronPanelRequest(
        announcements_enabled=True,
        group_ids=[approved],
        interval_minutes=60,
    )
    result = await miniapp_api.save_baron_panel(request, _admin={})
    assert result["settings"]["group_ids"] == [approved]

    request.group_ids = [-1002]
    with pytest.raises(HTTPException) as error:
        await miniapp_api.save_baron_panel(request, _admin={})
    assert error.value.status_code == 400


@pytest.mark.asyncio
async def test_admin_leads_endpoints(monkeypatch, tmp_path):
    from services.lead_agent.lead_db import LeadDatabase
    test_db = tmp_path / "test_leads.db"
    monkeypatch.setattr("services.lead_agent.lead_db.DEFAULT_DB_PATH", test_db)
    ldb = LeadDatabase(test_db)
    lead_record = ldb.upsert_lead(
        telegram_user_id=123456,
        username="test_model",
        first_name="Model",
        group_id=-1001,
        group_title="Test Group",
        detected_category="cam_show",
        confidence_score=95,
        detected_message="Özel şov için dm",
    )
    lead_id = lead_record["id"]
    admin_user = {"tenant_id": 1, "role": "admin", "telegram_id": 999}
    non_admin_user = {"tenant_id": 1, "role": "member", "telegram_id": 888}

    with pytest.raises(HTTPException) as err:
        await miniapp_api.get_admin_leads(current_tenant=non_admin_user)
    assert err.value.status_code == 403

    res = await miniapp_api.get_admin_leads(current_tenant=admin_user)
    assert res["success"] is True
    assert len(res["leads"]) == 1
    assert res["leads"][0]["username"] == "test_model"
    assert res["stats"]["total_leads"] == 1

    update_req = miniapp_api.LeadStatusUpdateRequest(status="contacted", notes="DM atıldı")
    update_res = await miniapp_api.update_admin_lead_status(lead_id, update_req, current_tenant=admin_user)
    assert update_res["success"] is True
    assert update_res["status"] == "contacted"

    # Verify not found
    with pytest.raises(HTTPException) as err2:
        await miniapp_api.update_admin_lead_status(99999, update_req, current_tenant=admin_user)
    assert err2.value.status_code == 404

