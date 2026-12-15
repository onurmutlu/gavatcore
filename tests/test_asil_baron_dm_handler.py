import json
from pathlib import Path
import sys
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from services.telegram.asil_baron import AsilBaronDMHandler
from services.telegram.asil_baron.announcements import ApprovedAnnouncementService
from services.telegram.asil_baron.groups import TelegramGroup, sync_group_environment
from services.telegram.asil_baron.state import ChatPreferenceStore
from asil_baron_launcher import list_joined_groups, message_preview
from userbot_session import UserbotSession


PROFILE = ROOT / "data" / "personas" / "asil_baron.json"


def _moderation(categories: dict[str, Any]) -> SimpleNamespace:
    category_object = SimpleNamespace(model_dump=lambda: categories)
    return SimpleNamespace(results=[SimpleNamespace(categories=category_object)])


def test_persona_has_exactly_30_inbound_reply_templates():
    profile = json.loads(PROFILE.read_text(encoding="utf-8"))
    assert len(profile["reply_messages"]) == 30
    assert profile["dm_only"] is True
    assert profile["autospam"] is False
    assert profile["group_spam_enabled"] is False
    assert profile["ai_disclosure"] is True


def test_handler_loads_profile_and_uses_stable_fallback():
    profile = AsilBaronDMHandler._load_profile(str(PROFILE))
    handler = object.__new__(AsilBaronDMHandler)
    handler.templates = profile["reply_messages"]
    first = handler._fallback("merhaba")
    second = handler._fallback("merhaba")
    assert first == second
    assert first in handler.templates


def test_allowed_user_id_parser():
    assert AsilBaronDMHandler._parse_allowed_user_ids("12, 34") == {12, 34}
    assert AsilBaronDMHandler._parse_allowed_user_ids("") == set()


@pytest.mark.asyncio
async def test_opt_in_mode_discloses_ai_once_before_user_opt_in(tmp_path):
    handler = object.__new__(AsilBaronDMHandler)
    handler.enabled = True
    handler.require_opt_in = True
    handler.allowed_user_ids = set()
    handler.preferences = ChatPreferenceStore(tmp_path / "preferences.json")
    handler.previous_response_ids = {}
    handler.pending_texts = {}
    handler.pending_events = {}
    handler.pending_tasks = {}
    handler.client = SimpleNamespace(send_message=AsyncMock())

    event = SimpleNamespace(
        out=False,
        is_private=True,
        raw_text="özel bir mesaj",
        sender_id=123,
        chat_id=123,
        get_sender=AsyncMock(return_value=SimpleNamespace(bot=False, is_self=False)),
    )

    await handler.handle_incoming_dm(event)

    assert handler.pending_tasks == {}
    assert handler.client.send_message.await_count == 1
    assert handler.preferences.get(123) == "prompted"

    await handler.handle_incoming_dm(event)
    assert handler.client.send_message.await_count == 1


@pytest.mark.asyncio
async def test_silent_mode_ignores_sender_outside_manual_allowlist(tmp_path):
    handler = object.__new__(AsilBaronDMHandler)
    handler.enabled = True
    handler.require_opt_in = False
    handler.allowed_user_ids = {999}
    handler.preferences = ChatPreferenceStore(tmp_path / "preferences.json")
    handler.previous_response_ids = {}
    handler.pending_texts = {}
    handler.pending_events = {}
    handler.pending_tasks = {}
    handler.client = SimpleNamespace(send_message=AsyncMock())

    event = SimpleNamespace(
        out=False,
        is_private=True,
        raw_text="merhaba",
        sender_id=123,
        chat_id=123,
        get_sender=AsyncMock(return_value=SimpleNamespace(bot=False, is_self=False)),
    )

    await handler.handle_incoming_dm(event)

    assert handler.pending_tasks == {}
    assert handler.client.send_message.await_count == 0


@pytest.mark.asyncio
async def test_invite_is_sent_only_after_explicit_request(tmp_path):
    handler = object.__new__(AsilBaronDMHandler)
    handler.enabled = True
    handler.require_opt_in = True
    handler.allowed_user_ids = set()
    handler.preferences = ChatPreferenceStore(tmp_path / "preferences.json")
    handler.preferences.set(123, "enabled")
    handler.previous_response_ids = {}
    handler.invite_url = "https://t.me/example"
    handler.client = SimpleNamespace(send_message=AsyncMock())

    event = SimpleNamespace(
        out=False,
        is_private=True,
        raw_text="/davet",
        sender_id=123,
        chat_id=123,
        get_sender=AsyncMock(return_value=SimpleNamespace(bot=False, is_self=False)),
    )

    await handler.handle_incoming_dm(event)

    handler.client.send_message.assert_awaited_once_with(
        123, "Topluluğa buradan katılabilirsin: https://t.me/example"
    )


def test_bubbles_are_short_and_limited_to_three():
    assert AsilBaronDMHandler._split_bubbles("bir ||| iki ||| üç ||| dört") == [
        "bir",
        "iki",
        "üç",
    ]


def test_moderation_blocks_critical_and_sexual_output():
    assert AsilBaronDMHandler._hard_stop(_moderation({"sexual/minors": True}))
    assert AsilBaronDMHandler._sexual(_moderation({"sexual": True}))
    assert not AsilBaronDMHandler._hard_stop(_moderation({"sexual": True}))


def test_userbot_session_honors_explicit_session_path(tmp_path):
    configured = tmp_path / "account.session"
    session = UserbotSession(
        "asilbaron",
        {"session_path": str(configured)},
        health_monitor=SimpleNamespace(),
    )
    assert session.session_path == str(configured)


def test_session_process_lock_rejects_duplicate_launcher(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    configured = tmp_path / "account.session"
    first = UserbotSession(
        "asilbaron", {"session_path": str(configured)}, health_monitor=SimpleNamespace()
    )
    second = UserbotSession(
        "asilbaron", {"session_path": str(configured)}, health_monitor=SimpleNamespace()
    )
    first.acquire_process_lock()
    try:
        with pytest.raises(RuntimeError, match="başka bir GavatCore sürecinde"):
            second.acquire_process_lock()
    finally:
        first.release_process_lock()


def test_announcements_require_discovered_admin_approved_groups(monkeypatch):
    monkeypatch.setenv("ANNOUNCEMENT_ENABLED", "true")
    monkeypatch.setenv("ANNOUNCEMENT_APPROVED_GROUP_IDS", "-1002")
    monkeypatch.setenv("ARAYIS_SOURCE_GROUP_IDS", "-1001")
    service = ApprovedAnnouncementService(SimpleNamespace())

    with pytest.raises(ValueError, match="keşfedilmiş ARAYIŞ"):
        service.validate()


def test_message_preview_compacts_text_and_handles_media():
    assert message_preview(SimpleNamespace(raw_text="  selam\n  nasılsın ")) == "selam nasılsın"
    assert message_preview(SimpleNamespace(raw_text="")) == "[medya/dosya]"


@pytest.mark.asyncio
async def test_group_listing_only_returns_group_dialogs(capsys):
    async def dialogs():
        yield SimpleNamespace(
            is_group=True,
            name="Test Grubu",
            entity=SimpleNamespace(id=123, username="testgrubu"),
        )
        yield SimpleNamespace(
            is_group=False,
            name="Özel Mesaj",
            entity=SimpleNamespace(id=456, username=None),
        )

    client = SimpleNamespace(iter_dialogs=dialogs)
    groups = await list_joined_groups(client)

    assert groups == [{"title": "Test Grubu", "id": 123, "username": "testgrubu"}]
    output = capsys.readouterr().out
    assert "Test Grubu" in output
    assert "Özel Mesaj" not in output


def test_group_sync_preserves_env_and_does_not_auto_approve(tmp_path):
    env_path = tmp_path / ".env"
    env_path.write_text("OPENAI_API_KEY=secret\n", encoding="utf-8")
    groups = [
        TelegramGroup("ARAYIŞ Sohbet", -1001, "arayissohbet"),
        TelegramGroup("OnlyVips", -1002, "onlyvips", is_admin=True),
        TelegramGroup("Alakasız", -1003, "other"),
    ]

    result = sync_group_environment(
        env_path,
        groups,
        source_patterns=["arayış"],
        invite_patterns=["onlyvips"],
    )

    content = env_path.read_text(encoding="utf-8")
    assert "OPENAI_API_KEY=secret" in content
    assert "ARAYIS_SOURCE_GROUP_IDS=-1001" in content
    assert "INVITE_DESTINATION_GROUP_IDS=-1002" in content
    assert "ASILBARON_INVITE_URL=https://t.me/onlyvips" in content
    assert "ADMINISTERED_GROUP_IDS=-1002" in content
    assert "ANNOUNCEMENT_APPROVED_GROUP_IDS" not in content
    assert [group.id for group in result["sources"]] == [-1001]


def test_announcement_service_variations_and_default_text(monkeypatch):
    monkeypatch.delenv("ANNOUNCEMENT_TEXT", raising=False)
    monkeypatch.delenv("ANNOUNCEMENT_TARGET_ALL_ARAYIS", raising=False)
    monkeypatch.setenv("ANNOUNCEMENT_APPROVED_GROUP_IDS", "-1001")
    monkeypatch.setenv("ARAYIS_SOURCE_GROUP_IDS", "-1001")
    service = ApprovedAnnouncementService(SimpleNamespace())
    assert len(service.variations) == len(set(service.variations)) >= 150
    assert all(msg.endswith("Bayanlar DM") for msg in service.variations)
    assert "bayanlar dm" in service.text.lower()
    first_cycle = [service.get_message_text() for _ in service.variations]
    assert len(set(first_cycle)) == len(service.variations)
    assert service.get_message_text() != first_cycle[-1]


def test_announcement_service_target_all_arayis(monkeypatch):
    monkeypatch.setenv("ANNOUNCEMENT_ENABLED", "true")
    monkeypatch.setenv("ANNOUNCEMENT_APPROVED_GROUP_IDS", "all")
    monkeypatch.setenv("ARAYIS_SOURCE_GROUP_IDS", "-1001,-1002")
    service = ApprovedAnnouncementService(SimpleNamespace())
    service.validate()
    assert set(service.target_ids) == {-1001, -1002}
    assert service.rejected_ids == []
    assert len(service.variations) == 30


def test_panel_selection_overrides_legacy_all_targeting(tmp_path, monkeypatch):
    from services.telegram.asil_baron import panel_state

    monkeypatch.setattr(panel_state, "SETTINGS_PATH", tmp_path / "settings.json")
    monkeypatch.setattr(panel_state, "GROUPS_PATH", tmp_path / "groups.json")
    monkeypatch.setenv("ANNOUNCEMENT_ENABLED", "true")
    monkeypatch.setenv("ANNOUNCEMENT_APPROVED_GROUP_IDS", "all")
    monkeypatch.setenv("ARAYIS_SOURCE_GROUP_IDS", "-1001,-1002")
    panel_state.save_group_catalog([
        {"id": -1001, "can_send_messages": True},
        {"id": -1002, "can_send_messages": True},
    ])
    panel_state.update_panel_settings({
        "announcements_enabled": True,
        "group_ids": [-1001],
        "interval_seconds": 3600,
    })

    service = ApprovedAnnouncementService(SimpleNamespace())
    service._apply_panel_settings()
    assert service.target_ids == [-1001]
    assert service.interval_seconds == 3600


@pytest.mark.asyncio
async def test_default_mode_does_not_disclose_ai_and_queues_reply(tmp_path):
    from collections import defaultdict, deque
    handler = object.__new__(AsilBaronDMHandler)
    handler.enabled = True
    handler.require_opt_in = False
    handler.hybrid_mode = True
    handler.allowed_user_ids = set()
    handler.preferences = ChatPreferenceStore(tmp_path / "preferences.json")
    handler.previous_response_ids = {}
    handler.pending_texts = defaultdict(list)
    handler.pending_events = {}
    handler.pending_tasks = {}
    handler.reply_times = defaultdict(deque)
    handler.max_replies_per_hour = 20
    handler.debounce_seconds = 60
    handler.client = SimpleNamespace(send_message=AsyncMock())

    event = SimpleNamespace(
        out=False,
        is_private=True,
        raw_text="selam",
        sender_id=555,
        chat_id=555,
        get_sender=AsyncMock(return_value=SimpleNamespace(bot=False, is_self=False)),
    )

    await handler.handle_incoming_dm(event)

    # Opt-in disclosure should NOT be sent
    assert handler.client.send_message.await_count == 0
    # The message should be queued for AI reply
    assert 555 in handler.pending_tasks
    assert handler.pending_texts[555] == ["selam"]
    handler.pending_tasks[555].cancel()


@pytest.mark.asyncio
async def test_hybrid_mode_outgoing_message_disables_ai_and_cancels_pending(tmp_path):
    import asyncio
    from collections import defaultdict
    handler = object.__new__(AsilBaronDMHandler)
    handler.enabled = True
    handler.hybrid_mode = True
    handler.preferences = ChatPreferenceStore(tmp_path / "preferences.json")
    handler.previous_response_ids = {}
    handler.pending_texts = defaultdict(list, {777: ["merhaba"]})
    handler.pending_events = {777: SimpleNamespace()}
    dummy_task = asyncio.create_task(asyncio.sleep(10))
    handler.pending_tasks = {777: dummy_task}

    event = SimpleNamespace(
        out=True,
        is_private=True,
        raw_text="ben buradayım canım",
        chat_id=777,
        id=99999,
    )

    await handler.handle_outgoing_dm(event)

    with pytest.raises(asyncio.CancelledError):
        await dummy_task
    assert 777 not in handler.pending_texts
    assert handler.preferences.get(777) == "disabled"


@pytest.mark.asyncio
async def test_hybrid_mode_outgoing_ai_on_re_enables_ai(tmp_path):
    handler = object.__new__(AsilBaronDMHandler)
    handler.enabled = True
    handler.hybrid_mode = True
    handler.preferences = ChatPreferenceStore(tmp_path / "preferences.json")
    handler.preferences.set(888, "disabled")
    handler.previous_response_ids = {888: "prev-id"}
    handler.pending_tasks = {}

    event = SimpleNamespace(
        out=True,
        is_private=True,
        raw_text="/ai_on",
        chat_id=888,
        id=1234,
    )

    await handler.handle_outgoing_dm(event)

    assert handler.preferences.get(888) == "enabled"
    assert 888 not in handler.previous_response_ids


@pytest.mark.asyncio
async def test_bot_sent_message_does_not_disable_ai(tmp_path):
    from collections import deque
    handler = object.__new__(AsilBaronDMHandler)
    handler.enabled = True
    handler.hybrid_mode = True
    handler.preferences = ChatPreferenceStore(tmp_path / "preferences.json")
    handler.preferences.set(999, "enabled")
    handler.previous_response_ids = {}
    handler.pending_tasks = {}
    handler._bot_sent_message_ids = {5001}
    handler._recent_bot_messages = {999: deque(["Bot otomatik yanıtı"])}

    # Event with matching ID
    event = SimpleNamespace(
        out=True,
        is_private=True,
        raw_text="Bot otomatik yanıtı",
        chat_id=999,
        id=5001,
    )

    await handler.handle_outgoing_dm(event)

    assert handler.preferences.get(999) == "enabled"


@pytest.mark.asyncio
async def test_generate_handles_normal_response():
    handler = object.__new__(AsilBaronDMHandler)
    handler.model_name = "gpt-5.4-mini"
    handler.prompt = "Sen Asil Baron'sun."
    handler.templates = ["Template 1", "Template 2"]
    handler.previous_response_ids = {}

    mock_create = AsyncMock(return_value=SimpleNamespace(id="resp_123", output_text=" Selam dostum! "))
    mock_mod = AsyncMock(return_value=SimpleNamespace(results=[SimpleNamespace(categories={})]))
    handler.openai = cast(
        Any,
        SimpleNamespace(
            responses=SimpleNamespace(create=mock_create),
            moderations=SimpleNamespace(create=mock_mod),
        ),
    )

    result = await handler._generate(12345, "Merhaba")
    assert result == "Selam dostum!"
    assert handler.previous_response_ids[12345] == "resp_123"


@pytest.mark.asyncio
async def test_generate_handles_async_stream_with_fallback():
    from openai import AsyncStream

    handler = object.__new__(AsilBaronDMHandler)
    handler.model_name = "gpt-5.4-mini"
    handler.prompt = "Sen Asil Baron'sun."
    handler.templates = ["Template 1", "Template 2"]
    handler.previous_response_ids = {}

    # Mock an AsyncStream object
    stream_mock = AsyncMock(spec=AsyncStream)
    mock_create = AsyncMock(return_value=stream_mock)
    mock_mod = AsyncMock(return_value=SimpleNamespace(results=[SimpleNamespace(categories={})]))
    handler.openai = cast(
        Any,
        SimpleNamespace(
            responses=SimpleNamespace(create=mock_create),
            moderations=SimpleNamespace(create=mock_mod),
        ),
    )

    result = await handler._generate(12345, "Merhaba")
    # Result should be one of the templates via _fallback, not crashing with AttributeError
    assert result in handler.templates


@pytest.mark.asyncio
async def test_generate_uses_grok_when_available():
    handler = object.__new__(AsilBaronDMHandler)
    handler.prompt = "Sen Asil Baron'sun."
    handler.templates = ["Template 1", "Template 2"]
    handler.ai_provider = "grok"
    handler.openai = cast(
        Any,
        SimpleNamespace(moderations=SimpleNamespace(create=AsyncMock(return_value=_moderation({})))),
    )

    mock_generate = AsyncMock(return_value="  Grok ile DM yanıtı ||| ikinci parça  ")
    handler.grok = cast(
        Any,
        SimpleNamespace(
            is_configured=True,
            generate_reply=mock_generate,
        ),
    )

    result = await handler._generate(12345, "Merhaba Baron")
    assert result == "Grok ile DM yanıtı ||| ikinci parça"
    mock_generate.assert_awaited_once()


@pytest.mark.asyncio
async def test_grok_only_skips_reply_instead_of_sending_a_template_when_unavailable():
    handler = object.__new__(AsilBaronDMHandler)
    handler.prompt = "Flörtöz ama açık cinsel içerik üretmeyen asistan."
    handler.templates = ["Hazır yanıt"]
    handler.ai_provider = "grok"
    handler.grok_only = True
    handler.openai = None
    handler.grok = cast(
        Any,
        SimpleNamespace(is_configured=True, generate_reply=AsyncMock(return_value="Merhaba")),
    )

    assert await handler._generate(12345, "Merhaba") is None


@pytest.mark.asyncio
async def test_grok_only_skips_explicit_output_without_canned_reply():
    handler = object.__new__(AsilBaronDMHandler)
    handler.prompt = "Flörtöz ama açık cinsel içerik üretmeyen asistan."
    handler.templates = ["Hazır yanıt"]
    handler.ai_provider = "grok"
    handler.grok_only = True
    handler.openai = cast(
        Any,
        SimpleNamespace(moderations=SimpleNamespace(
            create=AsyncMock(return_value=_moderation({"sexual": True}))
        )),
    )
    handler.grok = cast(
        Any,
        SimpleNamespace(is_configured=True, generate_reply=AsyncMock(return_value="Grok yanıtı")),
    )

    assert await handler._generate(12345, "Merhaba") is None


@pytest.mark.asyncio
async def test_generate_falls_back_to_template_when_grok_fails():
    handler = object.__new__(AsilBaronDMHandler)
    handler.prompt = "Sen Asil Baron'sun."
    handler.templates = ["Template 1", "Template 2"]
    handler.ai_provider = "grok"
    handler.openai = None

    mock_generate = AsyncMock(side_effect=RuntimeError("Grok service unavailable"))
    handler.grok = cast(
        Any,
        SimpleNamespace(
            is_configured=True,
            generate_reply=mock_generate,
        ),
    )

    result = await handler._generate(12345, "Merhaba Baron")
    assert result in handler.templates
