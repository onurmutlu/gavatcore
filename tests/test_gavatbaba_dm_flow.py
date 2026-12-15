from pathlib import Path

from handlers.dm_handler import (
    dm_conversation_state,
    should_send_auto_menu,
    should_send_followup,
    update_conversation_state,
)


def test_manual_intervention_stops_legacy_automatic_flow() -> None:
    dm_key = "dm:gavatbaba:12345"
    dm_conversation_state.clear()

    for _ in range(3):
        state = update_conversation_state(dm_key, bot_sent_message=True)

    assert state["auto_message_count"] == 3
    assert should_send_auto_menu(dm_key) is True

    state = update_conversation_state(dm_key, manual_intervention=True)
    assert state["phase"] == "manual_engaged"
    assert state["manual_mode_active"] is True
    assert state["auto_messages_paused"] is True
    assert state["auto_message_count"] == 0
    assert should_send_auto_menu(dm_key) is False
    assert should_send_followup(dm_key) is False

    state = update_conversation_state(dm_key, user_responded=True)
    assert state["phase"] == "manual_conversation"
    assert state["manual_mode_active"] is True
    assert state["auto_messages_paused"] is True

    for _ in range(5):
        state = update_conversation_state(dm_key, bot_sent_message=True)

    assert state["auto_message_count"] == 0
    assert should_send_auto_menu(dm_key) is False
    assert should_send_followup(dm_key) is False


def test_operator_takeover_persists_until_explicit_resume(tmp_path: Path, monkeypatch) -> None:
    import launchers.global_launcher as global_launcher

    monkeypatch.setattr(global_launcher, "ROOT_DIR", tmp_path)
    bot_info = global_launcher.BotInfo(
        key="gawatbaba",
        display_name="GavatBaba",
        phone="",
        persona_file=None,
        session_path=tmp_path / "gawatbaba.session",
    )

    first_runner = global_launcher.BotRunner(bot_info)
    first_runner.pause_chat(987654)
    assert first_runner.is_chat_paused(987654) is True

    restarted_runner = global_launcher.BotRunner(bot_info)
    assert restarted_runner.is_chat_paused(987654) is True

    restarted_runner.unpause_chat(987654)
    resumed_runner = global_launcher.BotRunner(bot_info)
    assert resumed_runner.is_chat_paused(987654) is False
