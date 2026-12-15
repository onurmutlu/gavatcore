"""Reconcile one OS process per explicitly enabled tenant bot."""

from __future__ import annotations

import asyncio
import fcntl
import logging
import os
from pathlib import Path
import sys
import time
from typing import Any

import aiosqlite
from dotenv import load_dotenv

from core.tenant_models import DB_PATH, TenantDatabase


ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "data" / "runtime" / "tenant-workers"
load_dotenv(ROOT / ".env")
log = logging.getLogger(__name__)


async def eligible_bots(database_path: Path) -> dict[int, int]:
    """Return bot_id -> Telegram account id, excluding the dedicated Baron worker."""
    async with aiosqlite.connect(database_path) as connection:
        rows = await (await connection.execute(
            """SELECT b.id, b.telegram_user_id FROM tenant_bots b
               JOIN tenants t ON t.id = b.tenant_id
               WHERE b.automation_enabled = 1 AND b.automation_paused = 0 AND b.is_active = 1
                 AND b.session_string IS NOT NULL AND b.telegram_user_id IS NOT NULL
                 AND datetime(b.bot_sub_expires_at) > CURRENT_TIMESTAMP
                 AND NOT EXISTS (
                   SELECT 1 FROM tenant_bots dedicated JOIN tenants owner ON owner.id = dedicated.tenant_id
                   WHERE owner.role = 'super_admin' AND dedicated.phone = ?
                     AND dedicated.telegram_user_id = b.telegram_user_id
                 )
               ORDER BY b.id""",
            (os.getenv("GAVATCORE_SYSTEM_PHONE", ""),),
        )).fetchall()
    # Never open the same Telegram account in two workers concurrently.
    result: dict[int, int] = {}
    seen_accounts: set[int] = set()
    for bot_id, account_id in rows:
        if int(account_id) not in seen_accounts:
            result[int(bot_id)] = int(account_id)
            seen_accounts.add(int(account_id))
    return result


class TenantWorkerSupervisor:
    def __init__(self, database_path: Path = ROOT / DB_PATH):
        self.database_path = database_path
        self.processes: dict[int, asyncio.subprocess.Process] = {}
        self.restart_after: dict[int, float] = {}

    async def set_status(self, bot_id: int, state: str, pid: int | None = None, error: str | None = None) -> None:
        async with aiosqlite.connect(self.database_path) as connection:
            previous = await (await connection.execute(
                """SELECT b.tenant_id, w.state FROM tenant_bots b
                   LEFT JOIN tenant_bot_workers w ON w.bot_id = b.id WHERE b.id = ?""",
                (bot_id,),
            )).fetchone()
            await connection.execute(
                """INSERT INTO tenant_bot_workers (bot_id, state, pid, updated_at, last_error)
                   VALUES (?, ?, ?, CURRENT_TIMESTAMP, ?)
                   ON CONFLICT(bot_id) DO UPDATE SET state = excluded.state, pid = excluded.pid,
                       updated_at = CURRENT_TIMESTAMP, last_error = excluded.last_error""",
                (bot_id, state, pid, error),
            )
            if previous and previous[1] != state:
                await TenantDatabase._insert_audit_event(
                    connection, int(previous[0]), "bot", "worker.state_changed",
                    f"Bot worker durumu {previous[1] or 'stopped'} → {state} olarak değişti",
                    target_type="bot", target_id=bot_id,
                    outcome="failed" if state == "error" else "success",
                    metadata={"previous_state": previous[1] or "stopped", "state": state,
                              "error": (error or "")[:500] or None},
                )
            await connection.commit()

    async def stop(self, bot_id: int) -> None:
        process = self.processes.pop(bot_id, None)
        if process and process.returncode is None:
            process.terminate()
            try:
                await asyncio.wait_for(process.wait(), timeout=10)
            except asyncio.TimeoutError:
                process.kill()
                await process.wait()
        await self.set_status(bot_id, "stopped")

    async def spawn_worker(self, bot_id: int) -> asyncio.subprocess.Process:
        RUNTIME.mkdir(parents=True, exist_ok=True)
        log_path = RUNTIME / f"bot-{bot_id}.log"
        with log_path.open("ab") as output:
            return await asyncio.create_subprocess_exec(
                sys.executable, "-m", "launchers.tenant_bot_worker", "--bot-id", str(bot_id),
                cwd=str(ROOT), stdout=output, stderr=output,
            )

    async def reconcile(self) -> None:
        desired = await eligible_bots(self.database_path)
        for bot_id, process in list(self.processes.items()):
            if bot_id not in desired:
                await self.stop(bot_id)
            elif process.returncode is not None:
                await process.wait()
                self.processes.pop(bot_id)
                self.restart_after[bot_id] = time.monotonic() + 60
                await self.set_status(bot_id, "error", error=f"Worker exited with code {process.returncode}; retry in 60s")
            else:
                await self.set_status(bot_id, "running", process.pid)
        for bot_id in desired:
            if bot_id in self.processes or self.restart_after.get(bot_id, 0) > time.monotonic():
                continue
            process = await self.spawn_worker(bot_id)
            self.processes[bot_id] = process
            await self.set_status(bot_id, "starting", process.pid)
            log.info("Started tenant bot worker %s as PID %s", bot_id, process.pid)

    async def run(self) -> None:
        RUNTIME.mkdir(parents=True, exist_ok=True)
        lock_path = RUNTIME / "supervisor.lock"
        with lock_path.open("a+") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise RuntimeError("Tenant worker supervisor is already running") from exc
            database = TenantDatabase(str(self.database_path))
            await database.initialize()
            async with aiosqlite.connect(self.database_path) as connection:
                row = await (await connection.execute(
                    "SELECT COUNT(*) FROM tenant_bot_workers WHERE state IN ('starting', 'running')"
                )).fetchone()
                stale_workers = int(row[0]) if row else 0
                await connection.execute(
                    """UPDATE tenant_bot_workers SET state = 'stopped', pid = NULL,
                       updated_at = CURRENT_TIMESTAMP WHERE state IN ('starting', 'running')"""
                )
                await connection.commit()
            if stale_workers:
                # Orphaned children watch their parent PID and exit within ten seconds.
                await asyncio.sleep(11)
            try:
                while True:
                    await self.reconcile()
                    await asyncio.sleep(5)
            finally:
                for bot_id in list(self.processes):
                    await self.stop(bot_id)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(TenantWorkerSupervisor().run())
