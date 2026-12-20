import sqlite3
from character_engine.adaptive_persona import Scope, RuleStore
from character_engine.adaptive_memory import MemoryStore
from character_engine.adaptive_runtime import AdaptiveRuntime, State, transition, reflect

def test_memory_and_runtime():
    db=sqlite3.connect(":memory:")
    rules, memory=RuleStore(db), MemoryStore(db)
    a,b=Scope("a","lale"),Scope("b","lale")
    memory.put(a,"u","language","Turkish",consent=True)
    assert memory.recall(a,"u")==[]
    assert memory.recall(b,"u",consent=True)==[]
    assert memory.recall(a,"u",consent=True)==["Turkish"]
    runtime=AdaptiveRuntime(rules,memory,{"mock":lambda s,c,m:"Hello"})
    args=dict(state=State.ACTIVE,provider="mock",authorize=lambda:True,moderate=lambda x:True)
    assert runtime.draft(a,"u","AI","Hi",**args)=="Hello"
    args["state"]=transition(State.ACTIVE,"stop")
    assert runtime.draft(a,"u","AI","Hi",**args) is None
    memory.forget(a,"u")
    assert memory.recall(a,"u",consent=True)==[]

def test_reflection():
    assert reflect("a","b",lambda a,b:{"score":0.5,"reason":"test"})["score"]==0.5
