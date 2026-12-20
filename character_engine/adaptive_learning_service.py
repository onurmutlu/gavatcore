"""Service boundary for verified operator feedback, no unsolicited collection."""
from .adaptive_external_consent import ExternalConsent
from .adaptive_consent import TrainingConsent
from .adaptive_openai_pipeline import ingest_openai
from .adaptive_dataset import DatasetStore

class LearningService:
    def __init__(self, db, *, client, model, reserve_budget, authorize):
        self.db = db
        self.external = ExternalConsent(db)
        self.consent = TrainingConsent(db)
        self.dataset = DatasetStore(db)
        self.client, self.model = client, model
        self.reserve_budget, self.authorize = reserve_budget, authorize

    def feedback(self, actor, scope, subject, message, corrected, *, enabled=False):
        if self.authorize(actor,scope,"feedback") is not True:
            raise PermissionError("Forbidden")
        return ingest_openai(self.db,scope,subject,message,corrected,
            client=self.client,model=self.model,reserve_budget=self.reserve_budget,
            external_consent=self.external.allowed,enabled=enabled)

    def export(self, actor, scope):
        if self.authorize(actor,scope,"export") is not True:
            raise PermissionError("Forbidden")
        import json
        seen=set()
        lines=[]
        for line in self.dataset.export_jsonl(scope,consent_check=lambda s:
                self.consent.allowed(scope,s) and self.external.allowed(scope,s)).splitlines():
            item=json.loads(line)
            key=tuple(" ".join(item[k].casefold().split()) for k in ("input","output"))
            if key not in seen and key[0] and key[1] and key[0]!=key[1]:
                seen.add(key)
                lines.append(line)
        return "".join(line+"\n" for line in lines)
