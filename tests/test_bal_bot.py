#!/usr/bin/env python3
"""
BAL BOT TESTLERİ
================

Bal (@balkutusuu) persona, karakter, prompt ve launcher mantığını doğrular.
Telegram'a bağlanmaz; telethon kurulu olmasa da çalışır.

Kullanım:
    pytest tests/test_bal_bot.py -v
"""

import importlib.util
import json
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

PERSONA = ROOT / "data/personas/bal.json"
CHARACTER = ROOT / "character_engine/character_config/balkutusuu.json"
LARA_PERSONA = ROOT / "data/personas/yayincilara.json"


def _load(rel: str, name: str):
    """Paket __init__ yan etkilerini atlamak için modülü dosya yolundan yükle."""
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def persona():
    return json.loads(PERSONA.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def character():
    return json.loads(CHARACTER.read_text(encoding="utf-8"))


# ---------- persona ----------
def test_persona_identity(persona):
    assert persona["username"] == "balkutusuu"
    assert persona["telegram_handle"] == "@balkutusuu"
    assert persona["phone"] == "+905377723841"


def test_persona_has_all_lara_fields(persona):
    lara = json.loads(LARA_PERSONA.read_text(encoding="utf-8"))
    assert set(lara) - set(persona) == set()


def test_payment_is_stars_only(persona):
    assert persona["payment_method"] == "telegram_stars"
    assert persona["papara_accounts"] == {} and persona["personal_iban"] == {}
    menu = persona["services_menu"]
    assert "Stars" in menu and "Papara" not in menu and "Enpara" not in menu and "IBAN" not in menu


def test_shop_config_matches_services():
    shop = json.loads((ROOT / "config/bal_shop.json").read_text(encoding="utf-8"))
    m = _load("gpt/prompts/balbot_prompt.py", "balbot_prompt")
    assert set(shop["products"]) == {s["id"] for s in m.BAL_SERVICES}
    for p in shop["products"].values():
        assert 1 <= len(p["title"]) <= 32 and 1 <= len(p["description"]) <= 255


def test_messages_unique_and_present(persona):
    general = persona["engaging_messages"]
    timed = [m for msgs in persona["engaging_messages_by_time"].values() for m in msgs]
    allm = general + timed
    assert len(general) >= 20
    assert len(allm) == len(set(allm)), "tekrarlanan mesaj var"


def test_time_slots_cover_known_buckets(persona):
    slots = persona["engaging_time_slots"]
    assert set(slots) == set(persona["engaging_messages_by_time"])


# ---------- karakter ----------
def test_character_loads(character):
    for key in ("name", "username", "system_prompt", "reply_mode", "template_replies", "gpt_settings"):
        assert key in character
    assert character["username"] == "balkutusuu"


def test_character_allowed_in_manager():
    src = (ROOT / "character_engine/character_manager.py").read_text(encoding="utf-8")
    assert '"balkutusuu"' in src


# ---------- prompt ----------
def test_prompt_utils():
    m = _load("gpt/prompts/balbot_prompt.py", "balbot_prompt")
    BAL_SYSTEM_PROMPT, BalPromptUtils = m.BAL_SYSTEM_PROMPT, m.BalPromptUtils
    out = BalPromptUtils.insertUserName("Ali")
    assert "Ali" in out and "{{user_name}}" not in out
    assert "Stars" in BAL_SYSTEM_PROMPT and "Enpara" not in BAL_SYSTEM_PROMPT and "Papara" not in BAL_SYSTEM_PROMPT
    assert "Ali" in BalPromptUtils.getContinuationPrompt("Ali")
    assert [s["id"] for s in BalPromptUtils.getServices()] == ["bal_dm", "bal_ses", "bal_vip"]


# ---------- launcher mantığı ----------
@pytest.fixture(scope="module")
def bot():
    """telethon ve config'i sahte modüllerle değiştirip BalBot'u Telegram'a bağlanmadan oluştur."""
    fake_tl = types.ModuleType("telethon")
    fake_tl.TelegramClient = lambda *a, **k: object()
    fake_tl.events = types.SimpleNamespace(NewMessage=lambda **k: None)
    fake_err = types.ModuleType("telethon.errors")
    for n in ("ChatWriteForbiddenError", "ChannelPrivateError", "FloodWaitError",
              "SlowModeWaitError", "UserBannedInChannelError"):
        setattr(fake_err, n, type(n, (Exception,), {}))
    fake_cfg = types.ModuleType("config")
    fake_cfg.TELEGRAM_API_ID, fake_cfg.TELEGRAM_API_HASH = 0, ""
    saved = {k: sys.modules.get(k) for k in ("telethon", "telethon.errors", "config")}
    sys.modules.update({"telethon": fake_tl, "telethon.errors": fake_err, "config": fake_cfg})
    try:
        mod = _load("launchers/bal_launcher.py", "bal_launcher")
        b = mod.BalBot()
        yield b
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v


@pytest.mark.parametrize("hour,quiet", [(1, False), (2, True), (5, True), (8, True), (9, False), (23, False)])
def test_quiet_hours(bot, hour, quiet):
    assert bot._in_range(hour, bot.quiet) is quiet


@pytest.mark.parametrize("hour,slot", [(10, "sabah"), (14, None), (20, "aksam"), (23, "gece"), (1, "gece")])
def test_time_slot_pool(bot, monkeypatch, hour, slot):
    import time as _t
    monkeypatch.setattr(_t, "localtime", lambda *a: _t.struct_time((2026, 12, 12, hour, 0, 0, 5, 346, 0)))
    pool = bot._current_pool()
    extra = bot.engaging_by_time.get(slot, []) if slot else []
    assert len(pool) == len(bot.engaging) + len(extra)
    for m in extra:
        assert m in pool


def test_system_prompt_uses_prompt_module(bot):
    assert "Ayşe" in bot._system_prompt_for("Ayşe")


def test_pick_avoids_recent(bot):
    picks = [bot._pick_message() for _ in range(10)]
    assert len(set(picks)) == len(picks)


def test_rate_limit(bot):
    import time as _t
    bot.sent_times.clear()
    for _ in range(bot.max_per_min):
        bot.sent_times.append(_t.time())
    assert bot._rate_ok() is False
    bot.sent_times.clear()
    assert bot._rate_ok() is True


def test_shop_config_validator_blocks_unpriced_sales():
    """Satış açılırsa fiyatsız veya davet linksiz ürün kabul edilmemeli."""
    import ast
    src = (ROOT / "launchers/bal_stars_shop.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "load_shop_config")
    ns = {"json": json, "Path": Path, "Dict": dict, "Any": object, "CONFIG": ROOT / "config/bal_shop.json"}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), "x", "exec"), ns)
    cfg = ns["load_shop_config"]()
    assert cfg["sales_enabled"] is False
    tmp = ROOT / "data/_bal_shop_test.json"
    try:
        bad = dict(cfg, sales_enabled=True)
        tmp.write_text(json.dumps(bad), encoding="utf-8")
        with pytest.raises(ValueError):
            ns["load_shop_config"](tmp)
    finally:
        tmp.unlink(missing_ok=True)
