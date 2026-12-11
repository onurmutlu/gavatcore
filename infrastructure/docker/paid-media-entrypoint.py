"""Fail closed before exposing the production panel."""
import os
import re
import sys

def validate_env(env):
    for name in ("JWT_SECRET_KEY", "SECRET_KEY", "PAID_MEDIA_OPERATOR_KEY"):
        if len(env.get(name, "")) < 32:
            raise ValueError(f"{name} requires at least 32 characters")
    if not env.get("DATABASE_URL"):
        raise ValueError("DATABASE_URL must be explicitly provisioned")
    if not env.get("PAID_MEDIA_OWNER_ID","").isdecimal() or int(env["PAID_MEDIA_OWNER_ID"]) <= 0:
        raise ValueError("PAID_MEDIA_OWNER_ID must be a positive SaaS user ID")
    if env.get("PAID_MEDIA_LIVE","0") not in ("0","1"):
        raise ValueError("PAID_MEDIA_LIVE must be 0 or 1")
    if env.get("PAID_MEDIA_LIVE") == "1":
        if not re.fullmatch(r"-100[0-9]+",env.get("PAID_MEDIA_CHANNEL_ID","")):
            raise ValueError("PAID_MEDIA_CHANNEL_ID must be configured")
        if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+",env.get("PAID_MEDIA_BOT_TOKEN","")):
            raise ValueError("PAID_MEDIA_BOT_TOKEN must be configured")

if __name__ == "__main__":
    try:
        validate_env(os.environ)
    except ValueError as exc:
        sys.exit(str(exc))
    os.umask(0o077)
    os.execvp("python",["python","-m","uvicorn","app.main:app","--host","0.0.0.0","--port","8000","--workers","1"])
