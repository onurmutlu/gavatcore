#!/usr/bin/env python3
"""GavatCore Showgirl Lead Agent & Sales Panel Launcher.

Starts the FastAPI Lead Management Dashboard and Telegram Group Listener.
Usage:
    ./.venv/bin/python launchers/showgirl_lead_agent_launcher.py --port 8088
"""
import argparse
import logging
import os
import sys
from pathlib import Path

# Add project root to sys.path
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import uvicorn
from services.lead_agent.web_panel import app

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("gavatcore.launcher.lead_agent")


def main():
    parser = argparse.ArgumentParser(description="GavatCore Showgirl Lead Agent & Management Panel")
    parser.add_argument("--host", default="0.0.0.0", help="Host IP (default: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=8088, help="Port to run web panel (default: 8088)")
    parser.add_argument("--reload", action="store_true", help="Enable uvicorn hot-reload")
    args = parser.parse_args()

    print("=" * 65)
    print("💃 GAVATCORE SHOWGIRL LEAD AGENT & SALES MANAGEMENT PANEL")
    print("=" * 65)
    print(f"🚀 Yönetim Paneli Başlatılıyor: http://localhost:{args.port}")
    print(f"🌐 Host: {args.host} | Port: {args.port}")
    print("🎯 Hedef: Telegram gruplarındaki şovcu/model profillerini tespit edip")
    print("          GavatCore Satış Botunu DM ile pazarlamak.")
    print("=" * 65)

    uvicorn.run(app, host=args.host, port=args.port, reload=args.reload)


if __name__ == "__main__":
    main()
