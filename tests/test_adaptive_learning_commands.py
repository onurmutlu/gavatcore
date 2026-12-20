import sqlite3
from character_engine.adaptive_consent import TrainingConsent
from character_engine.adaptive_persona import Scope
from character_engine.adaptive_learning_commands import handle_learning_command

def test_commands():
    consent=TrainingConsent(sqlite3.connect(":memory:"))
    scope=Scope("telegram:1","2")
    def call(text, **overrides):
        args=dict(scope=scope,subject="user",incoming=True,private=True,consent=consent,operator_enabled=True)
        args.update(overrides)
        return handle_learning_command(text,**args)
    assert call("/learn_confirm",incoming=False) is None
    assert call("/learn_confirm",private=False) is None
    assert call("/learn_on")
    assert not consent.allowed(scope,"user")
    assert call("/learn_confirm",operator_enabled=False)
    assert not consent.allowed(scope,"user")
    assert call("/learn_confirm")
    assert consent.allowed(scope,"user")
    assert call("/learn_off",operator_enabled=False)
    assert not consent.allowed(scope,"user")
