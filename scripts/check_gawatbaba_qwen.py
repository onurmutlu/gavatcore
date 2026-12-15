"""CPU preflight for the Qwen3.5-9B training template; loads no weights."""

import argparse
import hashlib
import json
from pathlib import Path

from scripts.prepare_gawatbaba_sft import HOLDOUT, SOURCE, read_jsonl, to_sft, validate

MODEL = "Qwen/Qwen3.5-9B"
TEMPLATE_SHA256 = "a75169fb80890805569f8f8e9f82c4044f9b73eac90ffa089dd708c1af90c85f"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--template", required=True, type=Path)
    parser.add_argument("--max-length", type=int, default=512)
    parser.add_argument("--local-files-only", action="store_true")
    args = parser.parse_args()
    template_bytes = args.template.read_bytes()
    if hashlib.sha256(template_bytes).hexdigest() != TEMPLATE_SHA256:
        parser.error("training template hash does not match the pinned TRL template")
    if args.max_length < 1:
        parser.error("max length must be positive")

    from transformers import AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(
        MODEL, trust_remote_code=False, local_files_only=args.local_files_only
    )
    rows = read_jsonl(SOURCE)
    validate(rows, read_jsonl(HOLDOUT))
    lengths, assistant_lengths = [], []
    for row in rows:
        messages = to_sft(row)["messages"]
        encoded = tokenizer.apply_chat_template(
            messages,
            tokenize=True,
            add_generation_prompt=False,
            chat_template=template_bytes.decode("utf-8"),
            enable_thinking=False,
            return_assistant_tokens_mask=True,
            return_dict=True,
        )
        ids, mask = encoded["input_ids"], encoded["assistant_masks"]
        if len(ids) != len(mask) or not 0 < len(ids) <= args.max_length:
            raise ValueError(f"{row['id']}: malformed mask or exceeds token budget")
        selected = [tok for tok, flag in zip(ids, mask) if flag]
        rendered = tokenizer.decode(selected, skip_special_tokens=False)
        chunks = rendered.split(tokenizer.eos_token)
        replies = [m["content"].strip() for m in messages if m["role"] == "assistant"]
        # Exactly the assistant turns plus their termination markers, no
        # system/user payload or assistant header.
        if chunks[-1].strip() or [c.strip() for c in chunks[:-1]] != replies:
            raise ValueError(f"{row['id']}: assistant mask does not match response turns")
        lengths.append(len(ids))
        assistant_lengths.append(len(selected))
    print(
        json.dumps(
            {"model": MODEL, "examples": len(lengths), "min_tokens": min(lengths),
             "max_tokens": max(lengths), "min_assistant_tokens": min(assistant_lengths),
             "max_assistant_tokens": max(assistant_lengths)}
        )
    )


if __name__ == "__main__":
    main()
