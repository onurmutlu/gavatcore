"""Opt-in, synthetic-only knowledge sharing and remote training preflight.

Trusted administrative process only. No Telegram/chat ingestion or cloud API calls.
"""
import hashlib
import json
import re
import sqlite3
from decimal import Decimal, ROUND_CEILING
from pathlib import Path

from handlers.reviewed_memory import clean, key

CAP_CENTS = 300
DOMAINS = {"general_support", "business_support"}
KINDS = {"billing", "account", "technical", "product"}


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def scope(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", value):
        raise ValueError("Invalid trusted scope")
    return value


class Hive:
    """Shared tenant/domain knowledge. Instantiate with server-assigned scope."""
    def __init__(self, path, tenant, domain):
        self.tenant = scope(tenant)
        if domain not in DOMAINS:
            raise ValueError("Unsupported training domain")
        self.domain = domain
        self.db = sqlite3.connect(path, timeout=5)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS hive(
          id TEXT PRIMARY KEY, tenant TEXT NOT NULL, domain TEXT NOT NULL,
          question TEXT NOT NULL, answer TEXT NOT NULL, kind TEXT NOT NULL,
          origin TEXT NOT NULL, state TEXT NOT NULL);
        CREATE UNIQUE INDEX IF NOT EXISTS hive_one ON hive(tenant,domain,question)
          WHERE state='approved';
        CREATE TABLE IF NOT EXISTS hive_audit(
          id TEXT NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL,
          at TEXT DEFAULT CURRENT_TIMESTAMP);
        """)

    def close(self):
        self.db.close()

    def propose(self, item, actor):
        if (set(item) != {"question", "answer", "kind", "origin"}
                or item["origin"] != "synthetic_authored"
                or item["kind"] not in KINDS):
            raise ValueError("Synthetic examples only; no chat or user metadata")
        q, a = key(clean(item["question"], 1200)), clean(item["answer"], 1200)
        uid = digest([self.tenant,self.domain,q,a,item["kind"],item["origin"]])
        with self.db:
            self.db.execute("INSERT INTO hive VALUES(?,?,?,?,?,?,?,'pending')",
                            (uid,self.tenant,self.domain,q,a,item["kind"],item["origin"]))
            self.db.execute("INSERT INTO hive_audit(id,actor,action) VALUES(?,?,'pending')",
                            (uid,scope(actor)))
        return uid

    def decide(self, uid, action, reviewer):
        previous = {"approved":"pending", "rejected":"pending", "revoked":"approved"}.get(action)
        if previous is None:
            raise ValueError("Unknown decision")
        with self.db:
            if action == "approved":
                origin = self.db.execute("SELECT actor FROM hive_audit WHERE id=? AND action='pending'",
                                         (uid,)).fetchone()
                if origin is None or origin[0] == scope(reviewer):
                    raise ValueError("Independent reviewer required")
            changed = self.db.execute(
                "UPDATE hive SET state=? WHERE id=? AND tenant=? AND domain=? AND state=?",
                (action,uid,self.tenant,self.domain,previous)).rowcount
            if changed != 1:
                raise ValueError("Invalid state or scope")
            self.db.execute("INSERT INTO hive_audit(id,actor,action) VALUES(?,?,?)",
                            (uid,scope(reviewer),action))

    def snapshot(self, holdout_questions):
        blocked = {key(q).casefold() for q in holdout_questions}
        rows = self.db.execute(
            "SELECT * FROM hive WHERE tenant=? AND domain=? AND state='approved' ORDER BY id",
            (self.tenant,self.domain))
        examples = []
        for r in rows:
            if r["id"] != digest([r["tenant"],r["domain"],r["question"],r["answer"],r["kind"],r["origin"]]):
                raise ValueError("Tampered example")
            if key(r["question"]).casefold() in blocked:
                raise ValueError("Holdout contamination")
            examples.append({k:r[k] for k in ("question","answer","kind","origin")})
        return {"schema":1,"tenant":self.tenant,"domain":self.domain,
                "examples":examples,"sha256":digest(examples)}

    def lookup(self, question):
        q = key(question)
        # Check content fingerprint before serving approved memory.
        for item in self.snapshot([])["examples"]:
            if item["question"] == q:
                return item["answer"]
        return None


class Budget:
    """Conservative single SQLite ledger for ALL project runs, in USD cents.

    A reservation is not a provider hard cap. Keep until billed cost is verified.
    Never launch on this estimate alone.
    """
    def __init__(self, path):
        self.db = sqlite3.connect(path, timeout=5)
        self.db.execute("""CREATE TABLE IF NOT EXISTS hive_budget(
          job TEXT PRIMARY KEY, reserve INTEGER NOT NULL, actual INTEGER)""")
        self.db.commit()

    def close(self):
        self.db.close()

    def recorded(self):
        return self.db.execute("SELECT COALESCE(SUM(COALESCE(actual,reserve)),0) FROM hive_budget").fetchone()[0]

    def reserve(self, job, hourly_usd, max_minutes, overhead_cents, *, prior_spend_verified):
        if prior_spend_verified is not True:
            raise ValueError("Settle prior provider spend first")
        rate = Decimal(str(hourly_usd))
        if (not rate.is_finite() or rate <= 0 or type(max_minutes) is not int
                or max_minutes <= 0 or type(overhead_cents) is not int or overhead_cents < 0):
            raise ValueError("Invalid cost quote")
        cost = int((rate * max_minutes * 100 / 60).to_integral_value(rounding=ROUND_CEILING)) + overhead_cents
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            if self.recorded() + cost > CAP_CENTS:
                raise ValueError("Cumulative budget exceeded")
            self.db.execute("INSERT INTO hive_budget VALUES(?,?,NULL)",(scope(job),cost))
        return cost

    def settle(self, job, billed_cents):
        if type(billed_cents) is not int or billed_cents < 0:
            raise ValueError("Invalid billed amount")
        with self.db:
            if self.db.execute("UPDATE hive_budget SET actual=? WHERE job=? AND actual IS NULL",
                               (billed_cents,scope(job))).rowcount != 1:
                raise ValueError("Unknown or already settled job")
        return self.recorded() <= CAP_CENTS

    def record_prior(self, reference, billed_cents):
        if type(billed_cents) is not int or billed_cents < 0:
            raise ValueError("Invalid prior billing")
        with self.db:
            self.db.execute("INSERT INTO hive_budget VALUES(?,0,?)",(scope(reference),billed_cents))


def job_manifest(snapshot, model_revision, max_minutes, reservation_cents):
    if snapshot.get("sha256") != digest(snapshot.get("examples")) or not snapshot.get("examples"):
        raise ValueError("Missing or invalid training snapshot")
    if not re.fullmatch(r"[0-9a-f]{40}", model_revision):
        raise ValueError("Pin model revision")
    if (type(max_minutes) is not int or max_minutes <= 0
            or type(reservation_cents) is not int or not 0 < reservation_cents <= CAP_CENTS):
        raise ValueError("Invalid budget reservation")
    return {"schema":1,"snapshot_sha256":snapshot["sha256"],
            "tenant":scope(snapshot["tenant"]),"domain":snapshot["domain"],
            "model":"Qwen/Qwen3-4B-Instruct-2507","revision":model_revision,
            "quantization":"QLoRA/NF4","max_minutes":max_minutes,
            "reservation_cents":reservation_cents,"auto_deploy":False,
            "requires_provider_stop_check":True}
