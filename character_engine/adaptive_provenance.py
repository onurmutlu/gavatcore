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
