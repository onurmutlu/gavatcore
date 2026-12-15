"""Inbound-only tenant keyword replies do not turn into outbound prospecting."""

from launchers.tenant_bot_worker import match_keyword_reply


def test_keyword_reply_requires_explicit_inbound_topic():
    settings = {"rules": [{
        "keywords": "bot kurulumu, grup yayını, GavatCore",
        "reply": "7 günlük denemeyi incele: https://t.me/GawatBabaBot?start=pricing",
    }]}
    assert match_keyword_reply(settings, "Grup yayını nasıl kurulur?").startswith("7 günlük")
    assert match_keyword_reply(settings, "GavatCore hakkında bilgi alabilir miyim?").startswith("7 günlük")
    assert match_keyword_reply(settings, "Selam Lara, nasılsın?") is None
    assert match_keyword_reply({"rules": []}, "bot kurulumu") is None
    assert match_keyword_reply({"rules": [{"keywords": "bot", "reply": "Yanıt"}]}, "robot") is None
