import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "ai"))

import build_lora_dataset as b  # noqa: E402


def msg(sender, text, from_id=None):
    return {"type": "message", "from": sender, "from_id": from_id or f"user_{sender}", "text": text}


def test_scrub_masks_personal_data():
    text = "ara 0532 556 64 96 ya da a@b.com, t.me/abc, @kullanici1 TR33 0006 1005 1978 6457 8413 26"
    out = b.scrub(text)
    for secret in ("0532", "a@b.com", "t.me", "@kullanici1", "6457"):
        assert secret not in out
    assert "[TELEFON]" in out and "[EPOSTA]" in out and "[IBAN]" in out


def test_flatten_text_parts():
    assert b.flatten_text(["a ", {"type": "bold", "text": "b"}]) == "a b"


def test_turns_merge_consecutive_and_use_bubble_separator():
    messages = [
        msg("Ali", "selam"),
        msg("Ali", "nasılsın"),
        msg("Bal", "iyiyim"),
        msg("Bal", "sen?"),
    ]
    turns = b.turns_from_messages(messages, "Bal", None)
    assert turns == [("user", "selam nasılsın"), ("assistant", "iyiyim ||| sen?")]


def test_samples_target_only_assistant_and_start_with_user():
    messages = [msg("Bal", "hoş geldin"), msg("Ali", "selam"), msg("Bal", "merhaba canım"), msg("Ali", "n'aber"), msg("Bal", "iyi")]
    turns = b.turns_from_messages(messages, "Bal", None)
    samples = b.build_samples(turns, "persona", min_reply_chars=2)
    assert len(samples) == 2  # ilk asistan mesajı bağlamsız olduğu için atılır
    for sample in samples:
        roles = [m["role"] for m in sample["messages"]]
        assert roles[0] == "system" and roles[1] == "user" and roles[-1] == "assistant"


def test_dedupe_and_split_small_set_has_no_val():
    sample = {"messages": [{"role": "system", "content": "p"}, {"role": "user", "content": "a"}, {"role": "assistant", "content": "b"}]}
    unique = b.dedupe([sample, sample])
    assert len(unique) == 1
    train, val = b.split(unique, 0.05, 1)
    assert len(train) == 1 and val == []


def test_cli_end_to_end(tmp_path):
    export = {"messages": [msg("Ali", "selam"), msg("Bal", "merhaba, 05325556496 ara"), msg("Ali", "tamam"), msg("Bal", "görüşürüz")]}
    src = tmp_path / "result.json"
    src.write_text(json.dumps(export), encoding="utf-8")
    out = tmp_path / "ds"
    assert b.main([str(src), "--assistant-name", "Bal", "--out", str(out)]) == 0
    rows = [json.loads(line) for line in (tmp_path / "ds.train.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 2
    assert "05325556496" not in json.dumps(rows)
