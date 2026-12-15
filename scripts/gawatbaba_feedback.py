"""Stage human-rewritten, synthetic feedback for an offline candidate; no chat ingestion."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

from scripts.prepare_gawatbaba_sft import HOLDOUT, SOURCE, read_jsonl, split_data, validate

FEEDBACK_FIELDS = {"id", "turns", "category", "reviewed", "source"}
FEEDBACK_SOURCE = "human_rewritten_synthetic"
MAX_ROWS = 500
MIN_ROWS = 10


def reviewed_examples(rows, seed, holdout):
    if not MIN_ROWS <= len(rows) <= MAX_ROWS:
        raise ValueError(f"submit {MIN_ROWS}–{MAX_ROWS} reviewed synthetic examples")
    converted = []
    for row in rows:
        if (set(row) != FEEDBACK_FIELDS or row["reviewed"] is not True or
                row["source"] != FEEDBACK_SOURCE):
            raise ValueError("accepts only explicitly reviewed synthetic examples without user metadata")
        converted.append({
            "id": row["id"], "turns": row["turns"], "category": row["category"],
            "source": "original_synthetic", "split": "train",
        })
    validate(seed + converted, holdout)
    return converted


def stage(rows, seed, holdout, *, steps):
    if not 10 <= steps <= 30:
        raise ValueError("feedback pilot requires 10–30 total steps")
    reviewed = reviewed_examples(rows, seed, holdout)
    train, validation = split_data(seed)  # Keep the original validation fold frozen.
    digest = sha256(json.dumps(
        sorted(rows, key=lambda row: row["id"]), sort_keys=True, ensure_ascii=False,
    ).encode()).hexdigest()

    def ranked(dataset):
        return sorted(dataset, key=lambda row: sha256(f"{digest}:{row['id']}".encode()).digest())

    # Round-robin categories before repeating a category in the candidate.
    groups = {}
    for row in ranked(reviewed):
        groups.setdefault(row["category"], []).append(row)
    review_order = []
    while any(groups.values()):
        for group in groups.values():
            if group:
                review_order.append(group.pop(0))
    fresh = review_order[:steps // 2]
    replay = ranked(train)[:steps - len(fresh)]
    mixed = []
    for i, row in enumerate(replay):
        mixed.append(row)
        if i < len(fresh):
            mixed.append(fresh[i])
    assert len(mixed) == steps
    return mixed, validation, {
        "reviewed_count": len(reviewed), "sampled_feedback_count": len(fresh), "replay_count": len(replay),
        "feedback_sha256": digest, "training_ids": [row["id"] for row in mixed],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reviewed_feedback", type=Path)
    parser.add_argument("--steps", type=int, default=20)
    args = parser.parse_args()
    try:
        _, _, report = stage(read_jsonl(args.reviewed_feedback), read_jsonl(SOURCE), read_jsonl(HOLDOUT),
                             steps=args.steps)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps({"state": "ready_for_candidate", **report}, indent=2))


if __name__ == "__main__":
    main()
