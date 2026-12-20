import sqlite3
from fastapi import FastAPI, Header
from fastapi.testclient import TestClient
from apis.adaptive_persona_api import build_router
from character_engine.adaptive_persona import Scope, RuleStore
from character_engine.adaptive_memory import MemoryStore
from character_engine.adaptive_admin import AdaptiveAdmin

def test_api_review_and_tenant_isolation():
    db = sqlite3.connect(":memory:", check_same_thread=False)
    rules = RuleStore(db)
    rid = rules.propose(Scope("a", "lale"), "Be concise")
    admin = AdaptiveAdmin(rules, MemoryStore(db), lambda actor, scope, action: actor == scope.tenant)
    def actor(x_actor: str = Header(...)):
        return x_actor
    app = FastAPI()
    app.include_router(build_router(actor, lambda: admin))
    with TestClient(app) as client:
        path = "/adaptive/a/lale/rules"
        assert client.get(path, headers={"X-Actor":"b"}).status_code == 403
        assert client.get(path, headers={"X-Actor":"a"}).json()[0]["id"] == rid
        assert client.patch(f"{path}/{rid}", headers={"X-Actor":"a"}, json={"status":"approved"}).status_code == 200
        assert client.get(path+"?status=approved", headers={"X-Actor":"a"}).json()[0]["id"] == rid
        assert client.patch(f"{path}/{rid}", headers={"X-Actor":"a"}, json={"status":"invalid"}).status_code == 422
    db.close()
