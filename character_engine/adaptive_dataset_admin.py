"""Authorized review interface for generalized candidates."""
from .adaptive_dataset import DatasetStore
from .adaptive_consent import TrainingConsent
from .adaptive_external_consent import ExternalConsent

class DatasetAdmin:
    def __init__(self, db, authorize):
        self.db=db
        self.authorize=authorize
        self.store=DatasetStore(db)
        self.consent=TrainingConsent(db)
        self.external=ExternalConsent(db)

    def check(self, actor, scope, action):
        if self.authorize(actor,scope,action) is not True:
            raise PermissionError("Forbidden")

    def list(self, actor, scope, limit=50):
        self.check(actor,scope,"dataset_read")
        if type(limit) is not int or not 1<=limit<=100:
            raise ValueError("Invalid limit")
        rows=self.db.execute("""SELECT id,input,output,approved FROM adaptive_training
            WHERE tenant=? AND persona=? ORDER BY id DESC LIMIT ?""",
            (scope.tenant,scope.persona,limit))
        return [dict(zip(("id","input","output","approved"),r)) for r in rows]

    def review(self, actor, scope, candidate_id, *, approve, privacy_reviewed=False):
        self.check(actor,scope,"dataset_review")
        if type(approve) is not bool:
            raise ValueError("Explicit decision required")
        if approve:
            self.store.approve(scope,candidate_id,privacy_reviewed=privacy_reviewed)
        else:
            with self.db:
                cur=self.db.execute("DELETE FROM adaptive_training WHERE tenant=? AND persona=? AND id=?",
                    (scope.tenant,scope.persona,candidate_id))
                if cur.rowcount!=1:
                    raise LookupError("Candidate not found")

    def metrics(self, actor, scope):
        self.check(actor,scope,"dataset_read")
        total,approved=self.db.execute("SELECT COUNT(*),COALESCE(SUM(approved),0) FROM adaptive_training WHERE tenant=? AND persona=?",
            (scope.tenant,scope.persona)).fetchone()
        return {"total":total,"approved":approved,"pending":total-approved}
