#!/usr/bin/env python3
"""
🤖 AI CONVERSATION STARTER OPTIMIZER (Phase 2 Upgrade)
=====================================================
Doğal sohbet açıcı mesajlar ile viral büyüme
ONUR METODU - Natural Conversation Edition
Phase 2: Reply Tracking, Auto-Learning AI, and Advanced Analytics
"""

import sys
from pathlib import Path

# Add project root to sys.path
ROOT_DIR = Path(__file__).resolve().parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core.conversation.optimizer import AIConversationOptimizer


def test_conversation_optimizer():
    """Test AI Conversation Optimizer Phase 2 capabilities."""
    optimizer = AIConversationOptimizer()
    print("🤖 AI Conversation Optimizer (Phase 2) Test Başlıyor...")

    # 1. Optimal mesaj al
    message = optimizer.get_optimal_conversation_starter("samimi_sohbet", "yayincilara", "test_group")
    print(f"📝 Optimal mesaj: {message}")

    # 2. AI mesaj üret
    ai_message = optimizer.generate_ai_conversation_starter("merak_uyandiran", "xxxgeisha")
    print(f"🤖 AI mesaj: {ai_message}")

    # 3. Simulated reply recording
    if message:
        print("🎯 Simüle edilmiş reply kaydediliyor...")
        optimizer.record_conversation_sent(
            message["message_id"],
            message["content"],
            "samimi_sohbet",
            "yayincilara",
            "test_group",
        )
        rep = optimizer.record_reply(
            message_id=message["message_id"],
            reply_text="Harika bir gün geçiriyorum, sen nasılsın? 😊",
            user_id="123456",
            user_name="Ahmet",
            latency_seconds=35.5,
            group_name="test_group",
            persona="yayincilara",
        )
        print(f"✅ Reply kaydedildi: {rep}")

    # 4. Auto-learning cycle
    evolution = optimizer.auto_learn_and_evolve()
    print(f"🧠 Auto-learning sonucu: {evolution}")

    # 5. Performance raporu
    report = optimizer.generate_performance_report()
    print("\n" + report)


if __name__ == "__main__":
    test_conversation_optimizer()