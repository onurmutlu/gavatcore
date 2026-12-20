"""Conservative revocation: archive every rule linked to a revoked subject."""
def ensure(db):
    db.execute("""CREATE TABLE IF NOT EXISTS adaptive_rule_sources (
        tenant TEXT NOT NULL, persona TEXT NOT NULL, rule_id INTEGER NOT NULL,
        subject TEXT NOT NULL, candidate_id INTEGER NOT NULL,
        PRIMARY KEY(tenant,persona,rule_id,subject,candidate_id))""")

def record_source(db,scope,rule_id,subject,candidate_id):
    with db:
        ensure(db)
        db.execute("INSERT OR IGNORE INTO adaptive_rule_sources VALUES(?,?,?,?,?)",
                   (scope.tenant,scope.persona,rule_id,subject,candidate_id))

def revoke_sources(db,scope,subject):
    ensure(db)
    db.execute("""UPDATE adaptive_rules SET status='archived'
        WHERE tenant=? AND persona=? AND id IN
        (SELECT rule_id FROM adaptive_rule_sources WHERE tenant=? AND persona=? AND subject=?)""",
        (scope.tenant,scope.persona,scope.tenant,scope.persona,subject))
    db.execute("DELETE FROM adaptive_rule_sources WHERE tenant=? AND persona=? AND subject=?",
        (scope.tenant,scope.persona,subject))

def quarantine_untracked(db,scope):
    """Explicit migration; archive untracked rules, including manually created ones."""
    with db:
        ensure(db)
        result=db.execute("""UPDATE adaptive_rules SET status='archived'
            WHERE tenant=? AND persona=? AND status!='archived' AND NOT EXISTS
            (SELECT 1 FROM adaptive_rule_sources s WHERE s.tenant=adaptive_rules.tenant
             AND s.persona=adaptive_rules.persona AND s.rule_id=adaptive_rules.id)""",
            (scope.tenant,scope.persona))
        return result.rowcount
