#!/usr/bin/env python3
"""
🧪 Test Suite for AI-Powered Conversation System Phase 2
========================================================
Validates Reply Tracking, Auto-Learning AI, and Advanced Analytics
"""

import os
import shutil
import tempfile
import pytest
from core.conversation.optimizer import AIConversationOptimizer
from core.conversation.launcher import AIConversationLauncher


@pytest.fixture
def temp_env():
    """Create a temporary directory with test SQLite DB and sample starters."""
    temp_dir = tempfile.mkdtemp()
    db_path = os.path.join(temp_dir, "test_conversation.db")
    starters_path = os.path.join(temp_dir, "test_starters.json")

    with open(starters_path, "w", encoding="utf-8") as f:
        f.write("""{
            "conversation_starters": {
                "samimi_sohbet": ["Gününüz nasıl geçiyor? 😊", "Tanışalım mı? 🤗"],
                "merak_uyandiran": ["İlginç konular konuşuluyor mu? 🤔"],
                "grup_aktivitesi": ["Etkinlik yapıyor muyuz? 🎉"],
                "pozitif_enerji": ["Güzel bir gün dilerim! ✨"],
                "arayisvips_soft_mention": ["@arayisonlyvips grubunda da var bu 💬"]
            },
            "persona_mapping": {
                "yayincilara": {"primary_categories": ["samimi_sohbet", "pozitif_enerji"]},
                "xxxgeisha": {"primary_categories": ["merak_uyandiran", "grup_aktivitesi"]},
                "babagavat": {"primary_categories": ["grup_aktivitesi", "pozitif_enerji"]}
            }
        }""")

    yield db_path, starters_path, temp_dir
    shutil.rmtree(temp_dir)


def test_database_initialization(temp_env):
    db_path, starters_path, _ = temp_env
    optimizer = AIConversationOptimizer(db_path=db_path, starters_path=starters_path)

    conn = optimizer._get_connection()
    cursor = conn.cursor()

    # Verify tables
    cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
    tables = {row[0] for row in cursor.fetchall()}
    assert "conversation_performance" in tables
    assert "conversation_replies" in tables
    assert "group_context" in tables
    assert "ai_generated_messages" in tables
    assert "auto_learning_metrics" in tables
    conn.close()


def test_starter_selection_and_tracking(temp_env):
    db_path, starters_path, _ = temp_env
    optimizer = AIConversationOptimizer(db_path=db_path, starters_path=starters_path)

    starter = optimizer.get_optimal_conversation_starter("samimi_sohbet", "yayincilara")
    assert starter is not None
    assert "content" in starter
    assert "message_id" in starter

    # Record sending message
    optimizer.record_conversation_sent(
        starter["message_id"],
        starter["content"],
        "samimi_sohbet",
        "yayincilara",
        "Test Megagroup",
    )

    analytics = optimizer.get_advanced_analytics()
    assert analytics["overall"]["total_sent"] >= 1


def test_reply_tracking_and_latency(temp_env):
    db_path, starters_path, _ = temp_env
    optimizer = AIConversationOptimizer(db_path=db_path, starters_path=starters_path)

    msg_id = "test_msg_001"
    content = "Selam ahali, gününüz nasıl geçiyor? 😊"
    optimizer.record_conversation_sent(msg_id, content, "samimi_sohbet", "yayincilara", "Test VIP")

    # Record incoming reply
    reply = optimizer.record_reply(
        message_id=msg_id,
        reply_text="Çok güzel geçiyor, seninki nasıl? ☕",
        user_id="998877",
        user_name="Caner",
        latency_seconds=42.0,
        group_name="Test VIP",
        persona="yayincilara",
    )

    assert reply["engagement_boost"] >= 2.0  # Base 1.5 + latency bonus 1.0
    assert reply["latency_seconds"] == 42.0

    analytics = optimizer.get_advanced_analytics()
    assert analytics["overall"]["total_replies"] == 1
    assert analytics["overall"]["reply_rate_percent"] == 100.0
    assert analytics["overall"]["avg_latency_seconds"] == 42.0


def test_auto_learning_evolution(temp_env):
    db_path, starters_path, _ = temp_env
    optimizer = AIConversationOptimizer(db_path=db_path, starters_path=starters_path)

    # Populate top performer
    msg_id = "winner_msg_01"
    optimizer.record_conversation_sent(msg_id, "En sevdiğiniz film nedir? 🎬", "merak_uyandiran", "xxxgeisha", "Sinema Grubu")
    optimizer.record_reply(msg_id, "Yıldızlararası kesinlikle!", latency_seconds=20.0, persona="xxxgeisha")
    optimizer.record_reply(msg_id, "Matrix bence!", latency_seconds=30.0, persona="xxxgeisha")

    # Trigger evolution
    result = optimizer.auto_learn_and_evolve(min_replies_for_evolution=1)
    assert result["status"] == "success"
    assert result["evolved_count"] >= 1

    # Check generated messages table
    conn = optimizer._get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM ai_generated_messages WHERE category = 'merak_uyandiran'")
    count = cursor.fetchone()[0]
    assert count >= 1
    conn.close()


def test_simulation_campaign(temp_env):
    db_path, starters_path, temp_dir = temp_env
    optimizer = AIConversationOptimizer(db_path=db_path, starters_path=starters_path)
    launcher = AIConversationLauncher(optimizer=optimizer, session_dir=temp_dir)

    sim_result = launcher.simulate_campaign(num_starters=4, simulated_reply_rate=1.0)
    assert sim_result["sent_count"] == 4
    assert sim_result["replies_count"] == 4
    assert os.path.exists(sim_result["report_path"])

    markdown_report = optimizer.generate_advanced_markdown_report()
    assert "AI-POWERED CONVERSATION SYSTEM RAPORU" in markdown_report
    assert "Reply Rate" in markdown_report
