"""One scheduler tick; disabled unless explicitly configured by operator."""
import os
import sys
from scripts.adaptive_feedback_submit import main as submit

def main():
    if os.getenv("ADAPTIVE_QUEUE_ENABLED")!="1":
        return
    names={"db":"ADAPTIVE_DB_PATH","budget-db":"ADAPTIVE_BUDGET_DB",
           "tenant":"ADAPTIVE_TENANT_ID","bot":"ADAPTIVE_BOT_ID",
           "model":"ADAPTIVE_OPENAI_MODEL","cap-microusd":"ADAPTIVE_CAP_MICROUSD",
           "request-ceiling-microusd":"ADAPTIVE_REQUEST_CEILING_MICROUSD"}
    args=["adaptive_feedback_submit","--run-queue","--batch-limit","1"]
    for flag,key in names.items():
        value=os.environ.get(key)
        if not value:
            raise SystemExit("Missing configuration: "+key)
        args.extend(["--"+flag,value])
    if os.getenv("ADAPTIVE_PAID_QUEUE_APPROVED")!="1":
        raise SystemExit("Explicit paid queue approval required")
    args.append("--confirm-paid-call")
    previous=sys.argv
    try:
        sys.argv=args
        submit()
    finally:
        sys.argv=previous

if __name__=="__main__":
    main()
