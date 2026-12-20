import pytest
from character_engine.adaptive_openai_runtime import LearningRuntime

def test_runtime(tmp_path):
    args=dict(client=object(),model="test",budget_path=str(tmp_path/"budget"),cap_microusd=100,request_ceiling_microusd=60)
    assert LearningRuntime.configure(**args) is None
    assert not (tmp_path/"budget").exists()
    runtime=LearningRuntime.configure(**args,enabled=True)
    assert not runtime.ledger.reserve("other",300)
    assert not runtime.ledger.reserve("test",301)
    assert runtime.ledger.reserve("test",300)
    assert not runtime.ledger.reserve("test",300)
    assert LearningRuntime.configure(**args,enabled=True).ledger.reserved()==60
