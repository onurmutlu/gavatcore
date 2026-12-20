"""Local trusted operator CLI. Requires OS-level database access; no network."""
import argparse
import json
import sqlite3
from pathlib import Path
from contextlib import closing
from character_engine.adaptive_worker import worker_scope
from character_engine.adaptive_dataset_admin import DatasetAdmin

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db",required=True)
    parser.add_argument("--tenant",type=int,required=True)
    parser.add_argument("--bot",type=int,required=True)
    parser.add_argument("action",choices=["list","metrics","approve","delete","rules","rule-approve","rule-archive","quarantine-legacy","queue-status","queue-recover"])
    parser.add_argument("--id",type=int)
    parser.add_argument("--privacy-reviewed",action="store_true")
    parser.add_argument("--queue-rule",action="store_true")
    parser.add_argument("--worker-stopped",action="store_true")
    args=parser.parse_args()
    path=Path(args.db)
    if not path.is_absolute() or not path.is_file():
        parser.error("Existing absolute database path required")
    scope=worker_scope(args.tenant,args.bot)
    with closing(sqlite3.connect(str(path),timeout=5)) as db:
        admin=DatasetAdmin(db,lambda actor,s,action:actor=="local-operator" and s==scope)
        actor="local-operator"
        if args.action in {"queue-status","queue-recover"}:
            from character_engine.adaptive_rule_queue import RuleQueue
            queue=RuleQueue(db)
            if args.action=="queue-status":
                rows=db.execute("SELECT status,count(*) FROM adaptive_rule_queue WHERE tenant=? AND persona=? GROUP BY status",(scope.tenant,scope.persona))
                print(json.dumps(dict(rows)))
            else:
                print(json.dumps({"recovered":queue.recover_interrupted(scope,actor=actor,authorize=lambda a,s,x:a==actor and s==scope,worker_stopped=args.worker_stopped)}))
        elif args.action=="quarantine-legacy":
            if not args.privacy_reviewed:
                parser.error("Explicit migration approval required")
            from character_engine.adaptive_persona import RuleStore
            from character_engine.adaptive_provenance import quarantine_untracked
            RuleStore(db)
            print(json.dumps({"archived":quarantine_untracked(db,scope)}))
        elif args.action in {"rules","rule-approve","rule-archive"}:
            from character_engine.adaptive_persona import RuleStore
            from character_engine.adaptive_memory import MemoryStore
            from character_engine.adaptive_admin import AdaptiveAdmin
            rules=AdaptiveAdmin(RuleStore(db),MemoryStore(db),
                lambda a,s,action:a==actor and s==scope)
            if args.action=="rules":
                print(json.dumps(rules.list_rules(actor,scope,"pending",50),ensure_ascii=False))
            else:
                if args.id is None:
                    parser.error("--id required")
                if args.action=="rule-approve" and not args.privacy_reviewed:
                    parser.error("Explicit privacy and rule review required")
                rules.review(actor,scope,args.id,"approved" if args.action=="rule-approve" else "archived")
                print("OK")
        elif args.action=="list":
            print(json.dumps(admin.list(actor,scope),ensure_ascii=False))
        elif args.action=="metrics":
            print(json.dumps(admin.metrics(actor,scope)))
        else:
            if args.id is None:
                parser.error("--id required")
            admin.review(actor,scope,args.id,approve=args.action=="approve",privacy_reviewed=args.privacy_reviewed)
            if args.action=="approve" and args.queue_rule:
                from character_engine.adaptive_rule_queue import RuleQueue
                print(json.dumps({"queued":RuleQueue(db).enqueue(scope,args.id)}))
            else:
                print("OK")

if __name__=="__main__":
    main()
