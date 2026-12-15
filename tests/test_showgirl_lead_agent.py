"""Unit and integration tests for Showgirl Lead Detection and Sales Agent System."""
import pytest
import tempfile
from pathlib import Path
from fastapi.testclient import TestClient

from services.lead_agent.lead_db import LeadDatabase
from services.lead_agent.lead_detector import ShowgirlLeadDetector
from services.lead_agent.outreach_agent import ShowgirlOutreachAgent
from services.lead_agent.web_panel import app, db as global_db, detector as global_detector


@pytest.fixture
def temp_db(tmp_path):
    db_file = tmp_path / "test_leads.db"
    return LeadDatabase(db_file)


@pytest.fixture
def detector():
    return ShowgirlLeadDetector(min_confidence_threshold=50)


def test_detector_cam_show(detector):
    """Detects cam show seller message accurately."""
    msg = "Kızlar ve beyler görüntülü şov seanslarım başladı, papara veya iban var 250₺ seanslık açıyorum dm gelin"
    res = detector.analyze(text=msg, sender_username="selin_show", has_media=True)

    assert res.is_lead is True
    assert res.category == "CAM_SHOW"
    assert res.confidence_score >= 60
    assert "görüntülü" in res.matched_keywords or "şov" in res.matched_keywords
    assert res.lead_type in ("HIGH_PRIORITY", "QUALIFIED")


def test_detector_archive_seller(detector):
    """Detects archive and video package seller."""
    msg = "Mega video arşivi 50+ video 200 foto full paket 150 tl iban havale ile hemen teslimat dm yazın"
    res = detector.analyze(text=msg, sender_username="cansu_arsiv", has_media=True)

    assert res.is_lead is True
    assert res.category == "ARCHIVE_MEDIA"
    assert res.confidence_score >= 60


def test_detector_vip_group(detector):
    """Detects VIP group subscription seller."""
    msg = "Özel VIP grup aboneliği aylık 300₺ içerik kanalıma alım açık katılmak isteyenler dm"
    res = detector.analyze(text=msg, sender_username="melisa_vip")

    assert res.is_lead is True
    assert res.category == "VIP_GROUP"
    assert res.confidence_score >= 50


def test_detector_negative_buyer_filtering(detector):
    """Correctly rejects buyers/lurkers seeking girls instead of selling."""
    msg = "Beyler show yapan kız var mı arayan var mı görüntülü yapacak bayan arıyorum fiyat ne kadar"
    res = detector.analyze(text=msg, sender_username="ahmet_34")

    assert res.is_lead is False
    assert res.confidence_score < 40


def test_detector_spam_filtering(detector):
    """Correctly rejects casino and crypto spam."""
    msg = "Sweet bonanza 1000 tl deneme bonusu yatırımsız freespin casino telegram link"
    res = detector.analyze(text=msg)

    assert res.is_lead is False
    assert res.confidence_score == 0
    assert res.category == "SPAM"


def test_database_lifecycle(temp_db):
    """Tests lead upsert, status updates, outreach recording, and statistics."""
    lead = temp_db.upsert_lead(
        telegram_user_id=12345678,
        username="model_ceren",
        first_name="Ceren",
        group_id=-10012345,
        group_title="Arayış VIP",
        detected_category="CAM_SHOW",
        confidence_score=85,
        detected_message="Görüntülü şov açılır dm gelin",
        notes="Test lead",
    )
    assert lead["id"] is not None
    assert lead["status"] == "discovered"
    assert lead["confidence_score"] == 85

    # Test duplicate upsert updates score and message
    updated = temp_db.upsert_lead(
        telegram_user_id=12345678,
        username="model_ceren",
        first_name="Ceren",
        group_id=-10012345,
        group_title="Arayış VIP",
        detected_category="CAM_SHOW",
        confidence_score=95,
        detected_message="Yeni seans açıyorum",
    )
    assert updated["id"] == lead["id"]
    assert updated["confidence_score"] == 95

    # Record outreach
    log_id = temp_db.record_outreach(lead["id"], "Selam Ceren, GavatCore botu ile...", status="sent")
    assert log_id > 0

    reloaded = temp_db.get_lead(lead["id"])
    assert reloaded["status"] == "contacted"
    assert reloaded["last_contact_at"] is not None

    # Change status to converted
    temp_db.update_lead_status(lead["id"], "converted", notes="Bot lisansı satın aldı")
    converted_lead = temp_db.get_lead(lead["id"])
    assert converted_lead["status"] == "converted"
    assert converted_lead["notes"] == "Bot lisansı satın aldı"

    # Statistics
    stats = temp_db.get_statistics()
    assert stats["total_leads"] == 1
    assert stats["converted"] == 1
    assert stats["today_contacted"] == 1


def test_outreach_pitch_generation(temp_db, detector):
    """Verifies category-tailored pitch generation."""
    agent = ShowgirlOutreachAgent(db=temp_db, detector=detector)

    lead_cam = {"detected_category": "CAM_SHOW", "first_name": "Ece", "username": "ece_cam"}
    pitch_cam = agent.generate_pitch(lead_cam)
    assert "Ece" in pitch_cam
    assert "seans" in pitch_cam.lower() or "show" in pitch_cam.lower() or "randevu" in pitch_cam.lower()

    lead_arch = {"detected_category": "ARCHIVE_MEDIA", "first_name": "Buse", "username": "buse_arsiv"}
    pitch_arch = agent.generate_pitch(lead_arch)
    assert "Buse" in pitch_arch
    assert "arşiv" in pitch_arch.lower() or "video" in pitch_arch.lower()


@pytest.mark.asyncio
async def test_outreach_agent_send_and_quota(temp_db, detector):
    """No transport cannot fake success; a real configured transport is recorded."""
    agent = ShowgirlOutreachAgent(db=temp_db, detector=detector)

    lead = temp_db.upsert_lead(
        telegram_user_id=999888,
        username="ezgi_model",
        first_name="Ezgi",
        group_id=-100,
        group_title="Test Group",
        detected_category="CAM_SHOW",
        confidence_score=80,
        detected_message="Show yapıyorum dm",
    )

    res = await agent.send_dm_to_lead(lead["id"])
    assert res["success"] is False
    assert temp_db.get_outreach_logs() == []

    sent = []

    async def fake_send(target, message):
        sent.append((target, message))
        return True

    agent.send_message_func = fake_send
    res = await agent.send_dm_to_lead(lead["id"])
    assert res["success"] is True
    assert "message" in res
    assert len(sent) == 1

    # Blacklist check
    temp_db.update_lead_status(lead["id"], "blacklisted")
    res_blacklisted = await agent.send_dm_to_lead(lead["id"])
    assert res_blacklisted["success"] is False
    assert "kara listede" in res_blacklisted["error"]


@pytest.mark.asyncio
async def test_fastapi_endpoints(tmp_path, monkeypatch):
    """Tests REST API endpoints and dashboard UI serving."""
    import httpx
    from services.lead_agent import web_panel

    isolated_db = LeadDatabase(tmp_path / "panel_leads.db")
    monkeypatch.setattr(web_panel, "db", isolated_db)
    monkeypatch.setattr(web_panel.outreach, "db", isolated_db)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        # 1. UI Dashboard page
        res_ui = await client.get("/")
        assert res_ui.status_code == 200
        assert "GavatCore" in res_ui.text
        assert "Şovcu Lead" in res_ui.text
        assert "fetch('api/stats')" in res_ui.text

        # 2. Stats
        res_stats = await client.get("/api/stats")
        assert res_stats.status_code == 200
        assert "total_leads" in res_stats.json()

        # 3. Simulate message
        sim_payload = {
            "text": "Kızlar ve beyler görüntülü şov 200₺ seansım başladı iban var dm gelin",
            "username": "api_test_girl",
            "first_name": "Dilara",
            "save_if_lead": True
        }
        res_sim = await client.post("/api/simulate", json=sim_payload)
        assert res_sim.status_code == 200
        data = res_sim.json()
        assert data["analysis"]["is_lead"] is True
        assert data["analysis"]["category"] == "CAM_SHOW"
        assert data["saved_lead"] is not None
        lead_id = data["saved_lead"]["id"]

        # 4. Get Lead
        res_lead = await client.get(f"/api/leads/{lead_id}")
        assert res_lead.status_code == 200
        assert res_lead.json()["lead"]["username"] == "api_test_girl"

        # 5. Update Status
        res_st = await client.post(f"/api/leads/{lead_id}/status", json={"status": "interested", "notes": "Fiyat sordu"})
        assert res_st.status_code == 200
        assert res_st.json()["new_status"] == "interested"

        # 6. Send DM
        res_dm = await client.post(f"/api/leads/{lead_id}/send-dm", json={"lead_id": lead_id})
        assert res_dm.status_code == 400
        assert "bağlı değil" in res_dm.json()["detail"]
        assert isolated_db.get_outreach_logs() == []
