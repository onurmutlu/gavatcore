"""Operator feedback entrypoint; never collects arbitrary incoming DMs."""
import sqlite3
from pathlib import Path
from contextlib import closing
from .adaptive_worker import worker_scope
from .adaptive_learning_service import LearningService

def submit_feedback(path, tenant_id, bot_id, subject, message, corrected, *,
                    actor, authorize, client, model, reserve_budget=None, enabled=False):
    if not Path(path).is_absolute():
        raise ValueError("Absolute database path required")
    if type(subject) is not int or subject <= 0:
        raise ValueError("Invalid subject")
    scope=worker_scope(tenant_id,bot_id)
    if authorize(actor,scope,"feedback") is not True:
        raise PermissionError("Forbidden")
    if enabled is not True or reserve_budget is None:
        return None
    with closing(sqlite3.connect(path,timeout=5)) as db:
        service=LearningService(db,client=client,model=model,
            reserve_budget=reserve_budget,authorize=authorize)
        return service.feedback(actor,scope,str(subject),message,corrected,enabled=True)
