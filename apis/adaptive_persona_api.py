"""Router factory: host must supply authenticated actor and scoped admin dependencies."""
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from character_engine.adaptive_persona import Scope
from character_engine.adaptive_admin import AdaptiveAdmin

class ReviewBody(BaseModel):
    status: Literal["pending", "approved", "archived"]

def build_router(get_actor, get_admin):
    router = APIRouter(prefix="/adaptive", tags=["Adaptive Persona"])

    def invoke(fn, *args):
        try:
            return fn(*args)
        except PermissionError:
            raise HTTPException(403, "Access denied")
        except LookupError:
            raise HTTPException(404, "Rule not found")
        except ValueError:
            raise HTTPException(422, "Invalid request")

    @router.get("/{tenant}/{persona}/rules")
    def rules(tenant: str, persona: str, status: str = "pending", limit: int = 50,
              actor=Depends(get_actor), admin: AdaptiveAdmin=Depends(get_admin)):
        return invoke(admin.list_rules, actor, Scope(tenant,persona), status, limit)

    @router.patch("/{tenant}/{persona}/rules/{rule_id}")
    def review(tenant: str, persona: str, rule_id: int, body: ReviewBody,
               actor=Depends(get_actor), admin: AdaptiveAdmin=Depends(get_admin)):
        invoke(admin.review, actor, Scope(tenant,persona), rule_id, body.status)
        return {"ok": True}

    @router.delete("/{tenant}/{persona}/memory/{user_id}")
    def forget(tenant: str, persona: str, user_id: str,
               actor=Depends(get_actor), admin: AdaptiveAdmin=Depends(get_admin)):
        invoke(admin.forget, actor, Scope(tenant,persona), user_id)
        return {"ok": True}

    return router
