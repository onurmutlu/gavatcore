"""Opt-in, scoped memory with expiration and deletion."""
import sqlite3
import time
from .adaptive_persona import Scope

class MemoryStore:
    def __init__(self, db: sqlite3.Connection):
        self.db = db
        with db:
            db.execute("""CREATE TABLE IF NOT EXISTS adaptive_memory (
                tenant TEXT, persona TEXT, user_id TEXT, key TEXT, value TEXT,
                expires REAL NOT NULL, PRIMARY KEY(tenant,persona,user_id,key))""")
    def put(self, scope: Scope, user_id: str, key: str, value: str, *, consent=False, ttl=86400*30):
        if not consent:
            raise PermissionError("Memory requires consent")
        if not user_id or not key or len(key)>100 or not value or len(value)>500 or not 0<ttl<=86400*90:
            raise ValueError("Invalid memory")
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO adaptive_memory VALUES(?,?,?,?,?,?)",
                            (scope.tenant,scope.persona,user_id,key,value,time.time()+ttl))
    def recall(self, scope: Scope, user_id: str, *, consent=False):
        if not consent:
            return []
        return [r[0] for r in self.db.execute(
            "SELECT value FROM adaptive_memory WHERE tenant=? AND persona=? AND user_id=? AND expires>? ORDER BY expires DESC LIMIT 8",
            (scope.tenant,scope.persona,user_id,time.time()))]
    def forget(self, scope: Scope, user_id: str):
        with self.db:
            self.db.execute("DELETE FROM adaptive_memory WHERE tenant=? AND persona=? AND user_id=?",
                            (scope.tenant,scope.persona,user_id))
