"""Explicit operator configuration; no provider calls during initialization."""
from dataclasses import dataclass
from .adaptive_budget import BudgetLedger

@dataclass(frozen=True)
class LearningRuntime:
    client: object
    model: str
    ledger: BudgetLedger

    @classmethod
    def configure(cls, *, client, model, budget_path, cap_microusd,
                  request_ceiling_microusd, enabled=False):
        if enabled is not True:
            return None
        if not isinstance(model,str) or not model.strip():
            raise ValueError("Explicit model required")
        if type(request_ceiling_microusd) is not int or request_ceiling_microusd<=0:
            raise ValueError("Verified request cost ceiling required")
        if client is None:
            raise ValueError("Explicit OpenAI client required")
        def quote(request_model,output_tokens):
            if request_model!=model or type(output_tokens) is not int or not 0<output_tokens<=300:
                return None
            return request_ceiling_microusd
        return cls(client,model,BudgetLedger(budget_path,cap_microusd,quote))

    def feedback(self,path,tenant_id,bot_id,subject,message,corrected,*,actor,authorize):
        from .adaptive_worker_feedback import submit_feedback
        return submit_feedback(path,tenant_id,bot_id,subject,message,corrected,
            actor=actor,authorize=authorize,client=self.client,model=self.model,
            reserve_budget=self.ledger.reserve,enabled=True)
