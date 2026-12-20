"""Worker-specific scope; never assume SaaS IDs match Telegram tenant IDs."""
import sqlite3
from pathlib import Path
from .adaptive_persona import Scope, RuleStore, compile_context

def worker_scope(tenant_id: int, bot_id: int) -> Scope:
    if type(tenant_id) is not int or type(bot_id) is not int or min(tenant_id, bot_id) <= 0:
        raise ValueError("Invalid worker identity")
    return Scope(f"telegram:{tenant_id}", str(bot_id))

def worker_instructions(path: str, tenant_id: int, bot_id: int, base: str) -> str:
    if not Path(path).is_absolute():
        raise ValueError("Adaptive database path must be absolute")
    db = sqlite3.connect(path, timeout=5)
    try:
        rules = RuleStore(db).approved(worker_scope(tenant_id, bot_id))
        system, _ = compile_context(base, rules, [])
        return system
    finally:
        db.close()

def worker_learning_command(path, tenant_id, bot_id, subject, text, enabled=False):
    from .adaptive_consent import TrainingConsent
    from .adaptive_learning_commands import handle_learning_command
    if not Path(path).is_absolute():
        raise ValueError("Adaptive database path must be absolute")
    if type(subject) is not int or subject <= 0:
        return None
    from contextlib import closing
    with closing(sqlite3.connect(path, timeout=5)) as db:
        try:
            return handle_learning_command(text,scope=worker_scope(tenant_id,bot_id),
                subject=str(subject),incoming=True,private=True,consent=TrainingConsent(db),
                operator_enabled=enabled)
        finally:
            db.close()
