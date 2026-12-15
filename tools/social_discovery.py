"""Offline group-quality ranking for aggregate GavatCore scan reports.

Only manually reviewed public group handles are eligible. No network, accounts,
member profiles, message contents, automatic joining or messaging.
"""
import argparse
import json
import math
import re
from pathlib import Path

HANDLE = re.compile(r"[a-z][a-z0-9_]{3,31}", re.ASCII)


def handle(value):
    if not isinstance(value, str):
        return None
    value = value.removeprefix("@").lower()
    return value if HANDLE.fullmatch(value) else None


def metric(row, key, maximum=None):
    value = row.get(key)
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(value) or value < 0
            or (maximum is not None and value > maximum)):
        raise ValueError(key)
    return value


def evaluate(row, review):
    name = handle(row.get("username"))
    if not name:
        return None
    result = {"group": name, "status": "review_required", "score": None}
    # A group label is not verification of individual members' ages or consent.
    if not isinstance(review, dict) or not all(
        review.get(k) is True for k in (
            "public_group", "adult_only_rules", "noncommercial_rules",
            "moderation_reviewed"
        )
    ):
        return result
    if row.get("status") != "ok" or row.get("truncated") is not False:
        result["status"] = "incomplete_sample"
        return result
    try:
        count = metric(row, "messages")
        activity = metric(row, "messages_per_day")
        reply = metric(row, "reply_share_pct", 100)
        links = metric(row, "link_share_pct", 100)
        price = metric(row, "price_share_pct", 100)
    except ValueError:
        result["status"] = "invalid_metrics"
        return result
    if count < 30:
        result["status"] = "insufficient_sample"
        return result
    # Proxies, not a measurement of actual spam, real humans, or safety.
    score = round(40 * (1 - price / 100) + 20 * (1 - links / 100)
                  + 30 * reply / 100 + 10 * min(activity / 30, 1), 1)
    result.update({"status": "low_commercial_signals" if price <= 10 and links <= 25
                   else "commercial_signals_present", "score": score,
                   "messages": count, "messages_per_day": activity,
                   "price_share_pct": price, "link_share_pct": links,
                   "reply_share_pct": reply})
    return result


def rank(report, reviews):
    rows = report.get("groups", [])
    if not isinstance(rows, list) or not isinstance(reviews, dict):
        raise ValueError("Expected groups array and review object")
    seen = set()
    results = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        name = handle(row.get("username"))
        # Ignore all non-allowlisted groups, including private groups.
        if name is None or name not in reviews:
            continue
        if name in seen:
            raise ValueError("Duplicate group in report")
        seen.add(name)
        result = evaluate(row, reviews[name])
        if result:
            results.append(result)
    return sorted(results, key=lambda r: (
        r["status"] != "low_commercial_signals", r["score"] is None,
        -(r["score"] or 0), r["group"]
    ))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("reviews", type=Path)
    args = parser.parse_args()
    report = json.loads(args.report.read_text(encoding="utf-8"))
    reviews = json.loads(args.reviews.read_text(encoding="utf-8"))
    print(json.dumps({"method": "aggregate_proxy_v1", "groups": rank(report, reviews)},
                     ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
