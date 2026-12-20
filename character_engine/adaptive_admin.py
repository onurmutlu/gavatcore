"""Transport-independent administrative interface."""
from .adaptive_persona import Scope, RuleStore
from .adaptive_memory import MemoryStore

class AdaptiveAdmin:
    def __init__(self, rules: RuleStore, memory: MemoryStore, authorize):
        self.rules, self.memory, self.authorize = rules, memory, authorize

    def _check(self, actor, scope, action):
        if not self.authorize(actor, scope, action):
            raise PermissionError("Access denied")

    def list_rules(self, actor, scope: Scope, status="pending", limit=50):
        self._check(actor, scope, "read")
        if status not in ("pending","approved","archived") or not 1<=limit<=100:
            raise ValueError("Invalid filter")
        rows = self.rules.db.execute(
            "SELECT id,rule,status FROM adaptive_rules WHERE tenant=? AND persona=? AND status=? ORDER BY id DESC LIMIT ?",
            (scope.tenant,scope.persona,status,limit))
        return [{"id":r[0],"rule":r[1],"status":r[2]} for r in rows]

    def review(self, actor, scope: Scope, rule_id: int, status: str):
        self._check(actor, scope, "review")
        self.rules.review(scope,rule_id,status)

    def forget(self, actor, scope: Scope, user_id: str):
        self._check(actor, scope, "forget")
        self.memory.forget(scope,user_id)
