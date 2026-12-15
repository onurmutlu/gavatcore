import pytest
from pathlib import Path
from services.telegram.stars_migration_campaign import (
    STARS_CAMPAIGN_TR,
    STARS_CAMPAIGN_EN,
    VEKIL_CAMPAIGN_TR,
    VEKIL_CAMPAIGN_EN,
    detect_language,
    get_campaign_message,
    init_db,
    is_already_contacted,
    record_outreach,
    get_outreach_stats,
)


def test_stars_campaign_messages_exact():
    assert "Telegram 17 Kasım'da duyurdu" in STARS_CAMPAIGN_TR
    assert "3 iş gününde kuruyoruz" in STARS_CAMPAIGN_TR
    assert "Telegram now requires Stars" in STARS_CAMPAIGN_EN
    assert "3 business days" in STARS_CAMPAIGN_EN
    assert "Vekil, Telegram Business hesabında" in get_campaign_message("tr", campaign_type="vekil")
    assert "Vekil is an AI assistant" in get_campaign_message("en", campaign_type="vekil")


def test_language_detection():
    # Turkish samples
    assert detect_language(title="TÜRKİYE ARAYIŞ SOHBET MUHABBET") == "tr"
    assert detect_language(title="Kız Arayış Sohbet Grubu") == "tr"
    assert detect_language(title="İZMİR ARAYIŞ SOHBET ❤️💙") == "tr"
    assert detect_language(title="İstanbul Tanışma İlanları", username="istanbultanisma") == "tr"
    assert detect_language(title="ATEŞLİ ARAYIŞ SOHBET GRUBU +18 👠") == "tr"

    # English samples
    assert detect_language(title="Crypto Trading Bot Official", username="cryptobots") == "en"
    assert detect_language(title="Telegram Bot Developers Community") == "en"
    assert detect_language(title="Global Discussion Club", sample_texts=["welcome to the group and enjoy"]) == "en"
    assert detect_language(title="DeFi Exchange Announcements") == "en"


def test_database_outreach_and_deduplication(tmp_path: Path):
    db_file = tmp_path / "test_stars_campaign.db"
    init_db(db_file)

    assert not is_already_contacted(12345, target_type="admin_dm", db_path=db_file)
    assert not is_already_contacted(-100999, target_type="group", db_path=db_file)

    # Record group broadcast
    record_outreach(
        target_type="group",
        target_id=-100999,
        language="tr",
        message_text=STARS_CAMPAIGN_TR,
        status="sent",
        source_group_id=-100999,
        source_group_title="Test TR Group",
        sent_by_bot="yayincilaraniz",
        db_path=db_file,
    )

    # Record admin DM
    record_outreach(
        target_type="admin_dm",
        target_id=12345,
        target_username="admin_alex",
        target_name="Alex Smith",
        source_group_id=-100888,
        source_group_title="Global Bots",
        language="en",
        message_text=STARS_CAMPAIGN_EN,
        status="sent",
        sent_by_bot="yayincilaraniz",
        db_path=db_file,
    )

    assert is_already_contacted(12345, target_type="admin_dm", db_path=db_file)
    assert is_already_contacted(-100999, target_type="group", db_path=db_file)
    assert not is_already_contacted(99999, target_type="admin_dm", db_path=db_file)

    stats = get_outreach_stats(db_file)
    assert stats["total_sent"] == 2
    assert stats["group_broadcasts"] == 1
    assert stats["admin_dms"] == 1
    assert stats["language_distribution"]["tr"] == 1
    assert stats["language_distribution"]["en"] == 1
