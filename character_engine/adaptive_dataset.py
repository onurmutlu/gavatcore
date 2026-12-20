"""Local dataset storage; callers must authenticate operators and subjects."""
import json
from .adaptive_privacy import mask

class DatasetStore:
    def __init__(self, db):
        self.db = db
        with db:
            db.execute("""CREATE TABLE IF NOT EXISTS adaptive_training (
                id INTEGER PRIMARY KEY, tenant TEXT NOT NULL, persona TEXT NOT NULL,
                subject TEXT NOT NULL, input TEXT NOT NULL, output TEXT NOT NULL,
                approved INTEGER NOT NULL DEFAULT 0)""")

    def add(self, scope, subject, candidate, *, consent):
        if consent is not True or not subject:
            raise PermissionError("Training consent required")
        if candidate.get("status") != "pending_privacy_review":
            raise ValueError("Expected pending candidate")
        values = [candidate.get(k) for k in ("input","output")]
        if not all(isinstance(v,str) and 0 < len(v.strip()) <= 1000 for v in values):
            raise ValueError("Invalid candidate")
        with self.db:
            return self.db.execute(
                "INSERT INTO adaptive_training(tenant,persona,subject,input,output) VALUES(?,?,?,?,?)",
                (scope.tenant,scope.persona,subject,*map(mask,values))).lastrowid

    def approve(self, scope, candidate_id, *, privacy_reviewed):
        if privacy_reviewed is not True:
            raise PermissionError("Privacy review required")
        with self.db:
            cur = self.db.execute("UPDATE adaptive_training SET approved=1 WHERE tenant=? AND persona=? AND id=?",
                                  (scope.tenant,scope.persona,candidate_id))
            if cur.rowcount != 1:
                raise LookupError("Candidate not found")

    def revoke(self, scope, subject):
        with self.db:
            self.db.execute("DELETE FROM adaptive_training WHERE tenant=? AND persona=? AND subject=?",
                            (scope.tenant,scope.persona,subject))

    def export_jsonl(self, scope, *, consent_check):
        rows = self.db.execute("SELECT subject,input,output FROM adaptive_training WHERE tenant=? AND persona=? AND approved=1 ORDER BY id",
                               (scope.tenant,scope.persona))
        return "".join(json.dumps({"input":a,"output":b},ensure_ascii=False)+"\n"
                       for subject,a,b in rows if consent_check(subject) is True)
