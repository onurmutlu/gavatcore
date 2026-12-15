#!/usr/bin/env python3
"""
🤖 AI-POWERED CONVERSATION LAUNCHER (Phase 2 Upgrade)
====================================================
Doğal sohbet açıcı mesajlar ile viral büyüme
ONUR METODU - Natural Conversation Edition
Phase 2: Multi-Bot Parallel Campaign & Real-Time Reply Tracking
"""

import sys
from pathlib import Path

# Add project root to sys.path
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core.conversation.launcher import AIConversationLauncher, main

if __name__ == "__main__":
    main()