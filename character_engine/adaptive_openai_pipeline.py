"""Explicitly authorized remote learning, disabled by default."""
from .adaptive_consent import TrainingConsent
from .adaptive_learning_pipeline import LearningPipeline
from .adaptive_openai_learning import OpenAILearningGeneralizer

def ingest_openai(db, scope, subject, message, corrected, *, client, model,
                  reserve_budget, external_consent, enabled=False):
    consent = TrainingConsent(db)
    def allowed():
        return consent.allowed(scope, subject) and external_consent(scope, subject) is True
    if enabled is not True or not allowed():
        return None
    adapter = OpenAILearningGeneralizer(client, model, reserve_budget,
                                        external_processing_allowed=allowed)
    def generate(a,b):
        result = adapter(a,b)
        if not allowed():
            raise PermissionError("Consent revoked")
        return result
    return LearningPipeline(db,generate).ingest(scope,subject,message,corrected,
                                               operator_enabled=True)
