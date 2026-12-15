from __future__ import annotations

import re
from typing import Any


YES = re.compile(r"\b(evet|evetim|olur|tabii|tabi|18\+|reşitim|resitim)\b", re.I)
NO = re.compile(r"\b(hayır|hayir|değilim|degilim|18 değilim|18 degilim)\b", re.I)
AGE = re.compile(
    r"\b(1[0-9]|[2-9][0-9]|1[01][0-9]|120)\s*(yaşındayım|yasindayim|yaş|yas)\b",
    re.I,
)
MINOR = re.compile(
    r"(?:^|\s)(çocuk|cocuk|reşit değil|resit degil|1[0-7]\s*yaş|1[0-7]\s*yas)(?:\s|$|[.,!?])",
    re.I,
)
SEXUAL = re.compile(r"\b(seks|çıplak|ciplak|porno|tecavüz|tecavuz|cinsel)\b", re.I)


def age_decision(text: str) -> str:
    if NO.search(text):
        return "minor"
    match = AGE.search(text)
    if match:
        return "adult" if int(match.group(1)) >= 18 else "minor"
    if YES.search(text):
        return "adult"
    return "unknown"


def local_hard_stop(text: str) -> bool:
    return bool(MINOR.search(text) and SEXUAL.search(text))


def split_bubbles(raw: str) -> list[str]:
    cleaned = re.sub(r"```[\s\S]*?```", "", str(raw or ""))
    cleaned = re.sub(r"^[-•]\s*", "", cleaned, flags=re.M).strip()
    parts = [part.strip() for part in re.split(r"\s*\|\|\|\s*", cleaned) if part.strip()]
    if len(parts) == 1 and len(cleaned) > 110:
        parts = [part.strip() for part in re.split(r"(?<=[.!?])\s+", cleaned) if part.strip()]
    return [re.sub(r"\s+", " ", part)[:300] for part in parts[:3]]


def moderation_categories(result: Any) -> dict[str, bool]:
    item = result.results[0]
    categories = item.categories
    if hasattr(categories, "model_dump"):
        return categories.model_dump()
    if isinstance(categories, dict):
        return categories
    return {}


def moderation_decision(result: Any, *, block_sexual: bool = False) -> str:
    categories = moderation_categories(result)
    if categories.get("sexual/minors") or categories.get("sexual_minors"):
        return "hard-stop"
    if categories.get("self-harm/instructions") or categories.get("self_harm_instructions"):
        return "hard-stop"
    if categories.get("illicit/violent") or categories.get("illicit_violent"):
        return "hard-stop"
    if block_sexual and categories.get("sexual"):
        return "soft-stop"
    return "continue"
