"""Explicit provider-specific processing permission."""
class ExternalConsent:
    def __init__(self, db):
        self.db = db
        with db:
            db.execute("""CREATE TABLE IF NOT EXISTS adaptive_external_consent (
                tenant TEXT NOT NULL, persona TEXT NOT NULL, subject TEXT NOT NULL,
                provider TEXT NOT NULL, granted INTEGER NOT NULL,
                PRIMARY KEY(tenant,persona,subject,provider))""")

    def allowed(self, scope, subject):
        row = self.db.execute("SELECT granted FROM adaptive_external_consent WHERE tenant=? AND persona=? AND subject=? AND provider='openai'",
                              (scope.tenant,scope.persona,subject)).fetchone()
        return row is not None and row[0] == 1

    def set(self, scope, subject, granted):
        """Caller must verify informed, explicit subject consent."""
        if type(granted) is not bool or not subject:
            raise ValueError("Explicit choice required")
        with self.db:
            self.db.execute("""INSERT INTO adaptive_external_consent VALUES(?,?,?,'openai',?)
                ON CONFLICT(tenant,persona,subject,provider) DO UPDATE SET granted=excluded.granted""",
                (scope.tenant,scope.persona,subject,int(granted)))
            if not granted:
                from .adaptive_provenance import revoke_sources
                # Schema initialization must not commit the consent transaction.
                if self.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='adaptive_rules'").fetchone():
                    revoke_sources(self.db,scope,subject)
