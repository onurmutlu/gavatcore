"""Trusted local operator only. Reads one consented correction from stdin."""
import argparse
import json
import sys
from pathlib import Path
from character_engine.adaptive_openai_runtime import LearningRuntime
from character_engine.adaptive_worker import worker_scope

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",required=True)
    p.add_argument("--budget-db",required=True)
    p.add_argument("--tenant",type=int,required=True)
    p.add_argument("--bot",type=int,required=True)
    p.add_argument("--subject",type=int)
    p.add_argument("--candidate-id",type=int,help="Extract a rule from an approved candidate")
    p.add_argument("--model",required=True)
    p.add_argument("--cap-microusd",type=int,required=True)
    p.add_argument("--request-ceiling-microusd",type=int,required=True)
    p.add_argument("--confirm-paid-call",action="store_true")
    p.add_argument("--run-queue",action="store_true")
    p.add_argument("--batch-limit",type=int,default=1)
    a=p.parse_args()
    if not 1<=a.batch_limit<=100:
        p.error("Batch limit must be 1–100")
    if a.run_queue and a.candidate_id is not None:
        p.error("Choose queue or individual candidate")
    if not a.confirm_paid_call:
        p.error("Explicit paid-call approval required")
    if not Path(a.db).is_absolute() or not Path(a.db).is_file():
        p.error("Existing absolute database path required")
    scope=worker_scope(a.tenant,a.bot)
    if a.candidate_id is not None or a.run_queue:
        from contextlib import closing
        import sqlite3
        from openai import OpenAI
        from character_engine.adaptive_rule_learning import extract_rule
        runtime=LearningRuntime.configure(client=OpenAI(max_retries=0),model=a.model,
            budget_path=a.budget_db,cap_microusd=a.cap_microusd,
            request_ceiling_microusd=a.request_ceiling_microusd,enabled=True)
        with closing(sqlite3.connect(a.db,timeout=5)) as db:
            options=dict(actor="local-operator",
                authorize=lambda actor,s,action:actor=="local-operator" and s==scope and action=="dataset_review",
                client=runtime.client,model=runtime.model,reserve_budget=runtime.ledger.reserve,enabled=True)
            if a.run_queue:
                from character_engine.adaptive_rule_queue import RuleQueue
                result=RuleQueue(db).drain(scope,limit=a.batch_limit,**options)
            else:
                result=extract_rule(db,scope,a.candidate_id,**options)
        print(json.dumps({"rule_id":result,"reserved_microusd":runtime.ledger.reserved()}))
        return
    if a.subject is None:
        p.error("--subject required for feedback")
    raw=sys.stdin.read(32769)
    if len(raw)>32768:
        p.error("Input too large")
    try:
        item=json.loads(raw)
        if set(item)!={"message","corrected"} or not all(isinstance(v,str) and 0<len(v)<=4000 for v in item.values()):
            raise ValueError()
    except (ValueError,TypeError):
        p.error("Expected message and corrected JSON strings")
    from openai import OpenAI
    runtime=LearningRuntime.configure(client=OpenAI(max_retries=0),model=a.model,
        budget_path=a.budget_db,cap_microusd=a.cap_microusd,
        request_ceiling_microusd=a.request_ceiling_microusd,enabled=True)
    result=runtime.feedback(a.db,a.tenant,a.bot,a.subject,item["message"],item["corrected"],
        actor="local-operator",authorize=lambda actor,s,action:actor=="local-operator" and s==scope and action=="feedback")
    print(json.dumps({"candidate_id":result,"reserved_microusd":runtime.ledger.reserved()}))

if __name__=="__main__":
    main()
