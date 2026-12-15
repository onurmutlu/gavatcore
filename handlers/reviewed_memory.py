"""Local operator memory. Never ingest conversation history or Telegram callbacks."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import unicodedata


def key(text):
    # Preserve numbers, punctuation, negation and case. No fuzzy intent inference.
    return " ".join(unicodedata.normalize("NFC", text).split())


def clean(text, limit):
    if (not isinstance(text, str) or not text.strip() or len(text) > limit
            or text.strip().startswith("/") or not any(c.isalpha() for c in text)
            or any(unicodedata.category(c).startswith("C") for c in text)
            or re.search(r"@|https?[:/]|www\.|t\.me/|[<>]|\[INST\]|(?:\d\D*){6}", text, re.I)):
        raise ValueError("Review synthetic text and remove identifiers")
    return text.strip()


class ReviewedMemory:
    """One trusted operator, one server-assigned bot per instance."""
    def __init__(self, root, bot):
        if not isinstance(bot, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", bot):
            raise ValueError("Invalid bot key")
        self.bot = bot
        folder = Path(root) / bot
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.db = sqlite3.connect(folder / "memory.sqlite", timeout=1)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS entries(
              id INTEGER PRIMARY KEY, question TEXT NOT NULL, answer TEXT NOT NULL,
              category TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending',
              digest TEXT NOT NULL UNIQUE);
            CREATE UNIQUE INDEX IF NOT EXISTS single_answer
              ON entries(question) WHERE state='approved';
            CREATE TABLE IF NOT EXISTS audit(
              entry INTEGER, action TEXT, recorded TEXT DEFAULT CURRENT_TIMESTAMP);
        """)

    def close(self):
        self.db.close()

    def fingerprint(self, q, a, cat):
        return hashlib.sha256(json.dumps([self.bot, q, a, cat]).encode()).hexdigest()

    def propose(self, example):
        if (set(example) != {"source", "question", "answer", "category"}
                or example["source"] != "human_rewritten_synthetic"
                or example["category"] not in ("voice", "canon", "agency", "privacy", "limits", "stage")):
            raise ValueError("Expected a single synthetic pair without user metadata")
        q = key(clean(example["question"], 1200))
        a = clean(example["answer"], 800)
        cat = example["category"]
        if self.bot == "gawatbaba":
            from scripts.prepare_gawatbaba_sft import HOLDOUT, SOURCE, normalize, read_jsonl
            frozen = {normalize(t) for r in read_jsonl(HOLDOUT) for t in r["user_turns"]}
            seed = read_jsonl(SOURCE)
            frozen.update(normalize(t["content"]) for r in seed for t in r["turns"] if t["role"] == "user")
            if normalize(q) in frozen:
                raise ValueError("Reserved evaluation or seed prompt")
        with self.db:
            uid = self.db.execute(
                "INSERT INTO entries(question,answer,category,digest) VALUES(?,?,?,?)",
                (q, a, cat, self.fingerprint(q, a, cat))).lastrowid
            self.db.execute("INSERT INTO audit(entry,action) VALUES(?,'pending')", (uid,))
            return uid

    def checked(self, row):
        if row["digest"] != self.fingerprint(row["question"], row["answer"], row["category"]):
            raise ValueError("Modified correction")
        return row

    def decide(self, uid, action):
        previous = {"approved": "pending", "rejected": "pending", "quarantined": "approved",
                    "revoked": "approved"}[action]
        with self.db:
            row = self.db.execute("SELECT * FROM entries WHERE id=?", (uid,)).fetchone()
            if row is None or row["state"] != previous:
                raise ValueError("Invalid transition")
            if action == "approved":
                self.checked(row)
            if self.db.execute("UPDATE entries SET state=? WHERE id=? AND state=?",
                               (action, uid, previous)).rowcount != 1:
                raise ValueError("Stale decision")
            self.db.execute("INSERT INTO audit(entry,action) VALUES(?,?)", (uid, action))

    def readiness(self):
        n = self.db.execute("SELECT COUNT(*) FROM entries WHERE state='approved'").fetchone()[0]
        if self.bot != "gawatbaba":
            return {"state": "memory_only", "approved": n}
        if n < 10:
            return {"state": "collecting", "approved": n}
        try:
            _, report = self.candidate()
        except ValueError:
            return {"state": "needs_review", "approved": n}
        return {"state": "ready_for_candidate", **report}

    def lookup(self, text):
        row = self.db.execute("SELECT * FROM entries WHERE question=? AND state='approved'",
                              (key(text),)).fetchone()
        if not row:
            return None
        return self.checked(row)["answer"]

    def status(self):
        return [dict(r) for r in self.db.execute(
            "SELECT id,state,category,question,answer FROM entries ORDER BY id")]

    def candidate(self):
        if self.bot != "gawatbaba":
            raise ValueError("A separate persona-specific dataset is required")
        from scripts.gawatbaba_feedback import stage, SOURCE, HOLDOUT, read_jsonl
        records = []
        for item in self.db.execute("SELECT * FROM entries WHERE state='approved' ORDER BY id"):
            row = self.checked(item)
            records.append(dict(id=f"gb-train-{1000000+row['id']}", category=row["category"],
                                reviewed=True, source="human_rewritten_synthetic",
                                turns=[dict(role="user", content=row["question"]),
                                       dict(role="assistant", content=row["answer"])]))
        _, _, report = stage(records, read_jsonl(SOURCE), read_jsonl(HOLDOUT), steps=20)
        return records, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.home()/".gavatcore-review")
    parser.add_argument("--bot", required=True)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("propose").add_argument("file", type=Path)
    sub.add_parser("list")
    sub.add_parser("export").add_argument("file", type=Path)
    for state in ("approved","rejected","quarantined","revoked"):
        sub.add_parser(state).add_argument("id", type=int)
    args = parser.parse_args()
    memory = ReviewedMemory(args.root, args.bot)
    try:
        if args.action == "list":
            print(json.dumps(memory.status(), ensure_ascii=False, indent=2))
        elif args.action == "propose":
            print(memory.propose(json.loads(args.file.read_text(encoding="utf-8"))))
        elif args.action == "export":
            rows, report = memory.candidate()
            with args.file.open("x", encoding="utf-8") as f:
                for row in rows:
                    print(json.dumps(row, ensure_ascii=False), file=f)
            print(json.dumps(report, indent=2))
        else:
            memory.decide(args.id, args.action)
            print(json.dumps(memory.readiness(), indent=2))
    finally:
        memory.close()


if __name__ == "__main__":
    os.umask(0o077)
    main()
