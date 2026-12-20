from types import SimpleNamespace
import pytest
from character_engine.adaptive_providers import CompatibleProvider, ProviderConfig

def test_budget_and_payload():
    calls=[]
    def create(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="hello"))])
    client=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    config=ProviderConfig("test")
    denied=CompatibleProvider(client,config,lambda *args:False)
    with pytest.raises(PermissionError):
        denied("system","memory","user")
    assert not calls
    allowed=CompatibleProvider(client,config,lambda *args:True)
    assert allowed("system","memory","user")=="hello"
    assert calls[0]["messages"][0]["content"]=="system"
    assert "memory" in calls[0]["messages"][1]["content"]
