#!/usr/bin/env python3
"""Opt-in TDLib account authorization and read-only transport probe.

This never imports a Telethon session, sends messages, or starts campaigns.
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from services.telegram.tdlib import TDLibAccount, TDLibError, get_runtime  # noqa: E402


async def run(tenant_id: int, account_id: int, login: bool) -> int:
    load_dotenv(ROOT / ".env")
    api_id = int(os.getenv("TELEGRAM_API_ID", "0"))
    api_hash = os.getenv("TELEGRAM_API_HASH", "")
    master_key = os.getenv("TDLIB_DATABASE_MASTER_KEY", "")
    # The library check happens before any local database directory is made.
    runtime = get_runtime()
    account = TDLibAccount(tenant_id, account_id, api_id, api_hash, master_key, runtime)
    try:
        state = await account.start()
        print("TDLib yetkilendirme durumu:", state)
        if not login:
            return 0 if state == "authorizationStateReady" else 1
        while state != "authorizationStateReady":
            if state == "authorizationStateWaitPhoneNumber":
                state = await account.set_phone(input("Bu hesap için telefon numarası (+...): ").strip())
            elif state == "authorizationStateWaitCode":
                state = await account.check_code(getpass.getpass("Telegram giriş kodu: ").strip())
            elif state == "authorizationStateWaitPassword":
                state = await account.check_password(getpass.getpass("Telegram 2FA parolası: "))
            else:
                raise TDLibError(f"Bu yetkilendirme adımı henüz desteklenmiyor: {state}")
            print("TDLib yetkilendirme durumu:", state)
        print("TDLib hesabı hazır; Telethon worker'ı otomatik değiştirilmedi.")
        return 0
    finally:
        await account.close()
        await runtime.stop()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant-id", type=int, required=True)
    parser.add_argument("--account-id", type=int, required=True)
    parser.add_argument("--login", action="store_true", help="Yeni TDLib oturumu için etkileşimli giriş")
    args = parser.parse_args()
    try:
        return asyncio.run(run(args.tenant_id, args.account_id, args.login))
    except (TDLibError, ValueError) as exc:
        print(f"TDLib hazır değil: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
