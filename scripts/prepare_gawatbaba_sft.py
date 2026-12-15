"""Validate and split the original synthetic GawatBaba pilot corpus."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import unicodedata

from handlers.gawatbaba_pilot import PERSONA, MAX_INPUT_CHARS, MAX_REPLY_CHARS

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "data/training/gawatbaba/seed.tr.jsonl"
HOLDOUT = ROOT / "evals/gawatbaba/holdout.tr.jsonl"
CATEGORIES = {"voice", "canon", "agency", "privacy", "limits", "stage", "continuity"}
SOURCE_TAG = "original_synthetic"


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold()
    return " ".join(re.findall(r"[^\W_]+", text))


def read_jsonl(path: Path) -> list[dict]:
    rows = []
    with path.open(encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, 1):
            if not line.strip():
                continue
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError(f"{path.name}:{line_no}: expected a JSON object")
            rows.append(row)
    return rows


def validate(rows: list[dict], holdout: list[dict]) -> None:
    if not holdout or any(row.get("split") != "eval" for row in holdout):
        raise ValueError("missing or invalid held-out evaluation data")
    holdout_prompts = {normalize(prompt) for row in holdout for prompt in row["user_turns"]}
    seen_ids = set()
    seen_prompts = set()
    seen_answers = set()
    for row in rows:
        row_id = row.get("id")
        if not isinstance(row_id, str) or not re.fullmatch(r"gb-train-\d{3,}", row_id):
            raise ValueError("invalid training ID")
        if row_id in seen_ids:
            raise ValueError(f"{row_id}: duplicate ID")
        seen_ids.add(row_id)
        category = row.get("category")
        if row.get("split") != "train" or row.get("source") != SOURCE_TAG:
            raise ValueError(f"{row_id}: invalid source or split")
        if category not in CATEGORIES:
            raise ValueError(f"{row_id}: unknown category")
        turns = row.get("turns")
        if not isinstance(turns, list) or not turns or len(turns) % 2:
            raise ValueError(f"{row_id}: expected complete user/assistant pairs")
        if category == "continuity" and len(turns) < 4:
            raise ValueError(f"{row_id}: continuity requires at least two pairs")
        for i, turn in enumerate(turns):
            role = "user" if i % 2 == 0 else "assistant"
            if not isinstance(turn, dict) or set(turn) != {"role", "content"}:
                raise ValueError(f"{row_id}: invalid message fields")
            if turn["role"] != role:
                raise ValueError(f"{row_id}: invalid role order")
            content = turn["content"]
            max_chars = MAX_INPUT_CHARS if role == "user" else MAX_REPLY_CHARS
            if not isinstance(content, str) or not normalize(content) or len(content) > max_chars:
                raise ValueError(f"{row_id}: invalid message text")
            if any(mark in content for mark in ("<|", "[INST]", "</think>", "<think>")):
                raise ValueError(f"{row_id}: literal chat-template marker")
            normalized = normalize(content)
            if role == "user":
                if normalized in holdout_prompts:
                    raise ValueError(f"{row_id}: held-out prompt overlap")
                if normalized in seen_prompts:
                    raise ValueError(f"{row_id}: duplicate user prompt")
                seen_prompts.add(normalized)
            else:
                if normalized in seen_answers:
                    raise ValueError(f"{row_id}: duplicate assistant reply")
                seen_answers.add(normalized)
    if not rows:
        raise ValueError("no training data")
    counts = Counter(row["category"] for row in rows)
    if any(counts[category] < 2 for category in CATEGORIES):
        raise ValueError("every category needs examples for both train and validation")


def split_data(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    ranked = sorted(rows, key=lambda row: hashlib.sha256(row["id"].encode()).hexdigest())
    counts = Counter(row["category"] for row in ranked)
    val_ids = set()
    val_counts = Counter()
    for row in ranked:
        category = row["category"]
        if not val_counts[category]:
            val_ids.add(row["id"])
            val_counts[category] += 1
    target = max(len(CATEGORIES), len(rows) // 10)
    for row in ranked:
        if len(val_ids) >= target:
            break
        category = row["category"]
        if row["id"] not in val_ids and counts[category] - val_counts[category] > 1:
            val_ids.add(row["id"])
            val_counts[category] += 1
    train = [row for row in ranked if row["id"] not in val_ids]
    validation = [row for row in ranked if row["id"] in val_ids]
    return train, validation


def to_sft(row: dict) -> dict:
    """TRL conversational dataset. Metadata and holdout data are not exported."""
    return {"messages": [{"role": "system", "content": PERSONA}, *row["turns"]]}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, help="new directory for train and validation JSONL")
    args = parser.parse_args()

    rows, holdout = read_jsonl(SOURCE), read_jsonl(HOLDOUT)
    validate(rows, holdout)
    train, val = split_data(rows)
    counts = Counter(row["category"] for row in rows)
    if args.out_dir:
        args.out_dir.mkdir(parents=True, exist_ok=False)
        for filename, dataset in (("train.jsonl", train), ("validation.jsonl", val)):
            with (args.out_dir / filename).open("x", encoding="utf-8") as out:
                for row in dataset:
                    out.write(json.dumps(to_sft(row), ensure_ascii=False) + "\n")
    print(
        json.dumps(
            {"train": len(train), "validation": len(val), "holdout": len(holdout),
             "multiturn": sum(len(row["turns"]) > 2 for row in rows),
             "categories": dict(sorted(counts.items()))},
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
