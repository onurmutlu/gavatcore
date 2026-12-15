"""Start one isolated Secretary Bot worker for each configured seller account."""

import asyncio
import logging
import os
import re
import signal
import sys

from dotenv import load_dotenv

from core.tenant_models import TenantDatabase

load_dotenv()
logger = logging.getLogger(__name__)
TOKEN_PATTERN = re.compile(r"^GAVATCORE_SELLER_BOT_(\d+)_TOKEN$")


async def main() -> None:
    db = TenantDatabase()
    await db.initialize()
    running = True
    children = {}
    loop = asyncio.get_running_loop()

    def stop() -> None:
        nonlocal running
        running = False

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop)
        except NotImplementedError:
            pass

    try:
        while running:
            configured = {int(match.group(1)) for key, value in os.environ.items()
                          if value and (match := TOKEN_PATTERN.match(key))}
            for account_id in configured:
                if account_id in children and children[account_id].returncode is None:
                    continue
                if not await db.get_account(account_id):
                    logger.error("Sekreter hesabı bulunamadı: %s", account_id)
                    continue
                env = dict(os.environ, GAVATCORE_SELLER_ACCOUNT_ID=str(account_id))
                children[account_id] = await asyncio.create_subprocess_exec(
                    sys.executable, "-m", "launchers.seller_secretary_worker", env=env
                )
                logger.info("Sekreter worker başlatıldı: hesap=%s", account_id)
            for account_id, child in list(children.items()):
                if account_id not in configured and child.returncode is None:
                    child.terminate()
                    await child.wait()
                    del children[account_id]
            await asyncio.sleep(15)
    finally:
        for child in children.values():
            if child.returncode is None:
                child.terminate()
        await asyncio.gather(*(child.wait() for child in children.values()), return_exceptions=True)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main())
