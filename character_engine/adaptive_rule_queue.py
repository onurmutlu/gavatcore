"""Queue only approved generalized candidate IDs, never raw messages."""
from .adaptive_consent import TrainingConsent
from .adaptive_external_consent import ExternalConsent

class RuleQueue:
    def __init__(self,db):
        self.db=db
        self.training=TrainingConsent(db)
        self.external=ExternalConsent(db)
        with db:
            db.execute("""CREATE TABLE IF NOT EXISTS adaptive_rule_queue(
                tenant TEXT, persona TEXT, candidate_id INTEGER,
                status TEXT NOT NULL DEFAULT 'pending',
                PRIMARY KEY(tenant,persona,candidate_id))""")

    def enqueue(self,scope,candidate_id):
        with self.db:
            row=self.db.execute("SELECT subject FROM adaptive_training WHERE tenant=? AND persona=? AND id=? AND approved=1",
                (scope.tenant,scope.persona,candidate_id)).fetchone()
            if not row or not self.training.allowed(scope,row[0]) or not self.external.allowed(scope,row[0]):
                return False
            return self.db.execute("INSERT OR IGNORE INTO adaptive_rule_queue(tenant,persona,candidate_id) VALUES(?,?,?)",
                (scope.tenant,scope.persona,candidate_id)).rowcount==1

    def run_one(self,scope,*,actor,authorize,client,model,reserve_budget,enabled=False):
        if enabled is not True:
            return None
        if authorize(actor,scope,"dataset_review") is not True:
            raise PermissionError("Forbidden")
        from .adaptive_rule_learning import extract_rule
        self.db.execute("BEGIN IMMEDIATE")
        try:
            row=self.db.execute("SELECT candidate_id FROM adaptive_rule_queue WHERE tenant=? AND persona=? AND status='pending' ORDER BY candidate_id LIMIT 1",
                (scope.tenant,scope.persona)).fetchone()
            if row:
                self.db.execute("UPDATE adaptive_rule_queue SET status='running' WHERE tenant=? AND persona=? AND candidate_id=?",
                    (scope.tenant,scope.persona,row[0]))
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise
        if not row:
            return None
        cid=row[0]
        status="failed"
        try:
            result=extract_rule(self.db,scope,cid,actor=actor,authorize=authorize,client=client,model=model,reserve_budget=reserve_budget,enabled=True)
            status="done" if result is not None else "skipped"
            return result
        finally:
            with self.db:
                self.db.execute("UPDATE adaptive_rule_queue SET status=? WHERE tenant=? AND persona=? AND candidate_id=?",
                    (status,scope.tenant,scope.persona,cid))

    def recover_interrupted(self,scope,*,actor,authorize,worker_stopped=False):
        """Only after operator verifies all workers for this scope have stopped.
        Do not retry automatically: a provider request may already have been billed."""
        if authorize(actor,scope,"dataset_review") is not True:
            raise PermissionError("Forbidden")
        if worker_stopped is not True:
            raise ValueError("Stop workers before recovery")
        with self.db:
            return self.db.execute("UPDATE adaptive_rule_queue SET status='failed' WHERE tenant=? AND persona=? AND status='running'",
                (scope.tenant,scope.persona)).rowcount

    def drain(self,scope,*,limit=10,**options):
        if type(limit) is not int or not 1<=limit<=100:
            raise ValueError("Invalid batch limit")
        results=[]
        for _ in range(limit):
            if not self.db.execute("SELECT 1 FROM adaptive_rule_queue WHERE tenant=? AND persona=? AND status='pending' LIMIT 1",
                (scope.tenant,scope.persona)).fetchone():
                break
            if options.get("enabled") is not True:
                break
            results.append(self.run_one(scope,**options))
        return results
