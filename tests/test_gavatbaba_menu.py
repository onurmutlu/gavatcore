from types import SimpleNamespace

import pytest

from services.telegram.unified_bot_handler import GavatBabaHook, UnifiedBotHandler
from utilities.menu_manager import ShowMenuManager


FORBIDDEN_PERSONAL_SERVICES = ("sesli sohbet", "görüntülü show")


def assert_gavatbaba_service_menu(menu: str) -> None:
    lowered = menu.casefold()
    assert "kız bağlant" in lowered
    assert "arşiv" in lowered
    assert "vip grup" in lowered
    # Unicode case-folding maps capital ASCII I to ``i`` (DANIŞMANLIK).
    assert "danişmanlik" in lowered or "danışmanlık" in lowered
    for forbidden in FORBIDDEN_PERSONAL_SERVICES:
        assert forbidden not in lowered


def test_gavatbaba_menu_aliases_resolve_to_service_menu() -> None:
    manager = ShowMenuManager()

    for alias in ("gavatbaba", "gawatbaba", "babagavat", "baba_gavat", "gawat_baba"):
        menu = manager.get_show_menu(alias)
        assert menu is not None
        assert_gavatbaba_service_menu(menu)


@pytest.mark.asyncio
async def test_gavatbaba_hook_serves_full_and_compact_menus() -> None:
    hook = GavatBabaHook()
    sender = SimpleNamespace(id=123, first_name="Test")

    full_menu = await hook.handle_command(None, sender, "/menu", "gavatbaba")
    compact_menu = await hook.handle_command(None, sender, "/kisa_menu", "gavatbaba")

    assert full_menu is not None
    assert compact_menu is not None
    assert_gavatbaba_service_menu(full_menu)
    assert "KIZ BAĞLANTI" in compact_menu
    assert "ARŞİV" in compact_menu
    assert "VIP GRUP" in compact_menu
    assert len(compact_menu) < len(full_menu)


@pytest.mark.asyncio
async def test_gavatbaba_natural_menu_question_is_deterministic() -> None:
    hook = GavatBabaHook()
    context = {}

    response = await hook.before_reply(
        None,
        SimpleNamespace(id=456),
        "Hizmetleriniz neler, fiyatlar ne?",
        "gawatbaba",
        context,
    )

    assert response is not None
    assert_gavatbaba_service_menu(response)
    assert "extra_prompt" not in context


def test_unified_handler_registers_all_gavatbaba_aliases() -> None:
    handler = UnifiedBotHandler()

    for alias in ("gavatbaba", "gawatbaba", "babagavat", "baba_gavat", "gawat_baba"):
        assert isinstance(handler.get_hook(alias), GavatBabaHook)
