"""Offline candidate generation; no automatic training or approval."""
from .adaptive_consent import TrainingConsent
from .adaptive_dataset import DatasetStore
from .adaptive_privacy import training_candidate

class LearningPipeline:
    def __init__(self, db, local_generalizer):
        self.db = db
        self.consent = TrainingConsent(db)
        self.dataset = DatasetStore(db)
        self.generalizer = local_generalizer

    def ingest(self, scope, subject, message, corrected, *, operator_enabled=False):
        if operator_enabled is not True or not self.consent.allowed(scope, subject):
            return None
        candidate = training_candidate(message, corrected, training_consent=True,
            operator_consent=True, local_generalizer=self.generalizer)
        # Serialize consent recheck and insertion against concurrent revocation.
        self.db.execute("BEGIN IMMEDIATE")
        try:
            if not self.consent.allowed(scope, subject):
                self.db.rollback()
                return None
            return self.dataset.add(scope, subject, candidate, consent=True)
        except BaseException:
            self.db.rollback()
            raise
