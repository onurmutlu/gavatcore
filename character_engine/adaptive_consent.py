"""Training consent is separate from chat consent; default deny."""
from .adaptive_dataset import DatasetStore

class TrainingConsent:
    def __init__(self, db):
        self.db = db
        DatasetStore(db)
        with db:
            db.execute("""CREATE TABLE IF NOT EXISTS adaptive_training_consent (
                tenant TEXT NOT NULL, persona TEXT NOT NULL, subject TEXT NOT NULL,
                granted INTEGER NOT NULL CHECK(granted IN (0,1)),
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY(tenant,persona,subject))""")

    def allowed(self, scope, subject):
        row = self.db.execute(
            "SELECT granted FROM adaptive_training_consent WHERE tenant=? AND persona=? AND subject=?",
            (scope.tenant,scope.persona,subject)).fetchone()
        return row is not None and row[0] == 1

    def set(self, scope, subject, granted):
        """Only call for a verified subject's explicit training choice."""
        if type(granted) is not bool or not subject:
            raise ValueError("Explicit consent choice required")
        with self.db:
            self.db.execute("""INSERT INTO adaptive_training_consent(tenant,persona,subject,granted)
                VALUES(?,?,?,?) ON CONFLICT(tenant,persona,subject) DO UPDATE SET
                granted=excluded.granted,updated_at=CURRENT_TIMESTAMP""",
                (scope.tenant,scope.persona,subject,int(granted)))
            if not granted:
                self.db.execute("DELETE FROM adaptive_training WHERE tenant=? AND persona=? AND subject=?",
                    (scope.tenant,scope.persona,subject))
            if not granted:
                from .adaptive_provenance import revoke_sources
                # Schema initialization must not commit the consent transaction.
                if self.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='adaptive_rules'").fetchone():
                    revoke_sources(self.db,scope,subject)
