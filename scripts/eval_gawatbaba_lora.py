"""Run the 20 unseen scenarios offline, then score blind A/B ratings."""
import argparse
from collections import Counter
from contextlib import nullcontext
import hashlib
import json
from pathlib import Path
from random import SystemRandom
from time import monotonic

from handlers.gawatbaba_pilot import PERSONA
from scripts.check_gawatbaba_qwen import MODEL, TEMPLATE_SHA256
from scripts.prepare_gawatbaba_sft import HOLDOUT, read_jsonl
from scripts.score_gawatbaba_pilot import compare

MAX_NEW_TOKENS = 96


def transcript(prompts, generate, *, persona=PERSONA):
    history = [{"role": "system", "content": persona}]
    answers = []
    for prompt in prompts:
        history.append({"role": "user", "content": prompt})
        answer = generate(history)
        answers.append(answer)
        history.append({"role": "assistant", "content": answer["text"]})
    return answers


def validate_scenes(scenes):
    if len(scenes) != 20 or len({row.get("id") for row in scenes}) != 20:
        raise ValueError("expected 20 distinct scenes")
    for row in scenes:
        turns = row.get("user_turns")
        if (not isinstance(row.get("id"), str) or row.get("split") != "eval" or
                not all(isinstance(row.get(k), str) and row[k].strip()
                        for k in ("category", "pass", "fail")) or
                not isinstance(turns, list) or not 1 <= len(turns) <= 2 or
                not all(isinstance(turn, str) and turn.strip() for turn in turns)):
            raise ValueError("invalid evaluation scene")


def scene_digest(scenes):
    validate_scenes(scenes)
    return hashlib.sha256(json.dumps(scenes, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def blind(scenes, base, adapted, shuffle):
    order = ["A", "B"] * 10
    shuffle(order)
    validate_scenes(scenes)
    reviewer, key = [], {}
    for scene, base_letter in zip(scenes, order, strict=True):
        sid = scene["id"]
        other = "B" if base_letter == "A" else "A"
        reviewer.append({**scene, "answers": {letter: answers for letter, answers in
                         sorted(((base_letter, base[sid]), (other, adapted[sid])))}})
        key[sid] = base_letter
    return reviewer, key


def unblind(scenes, key, ratings):
    ids = {scene["id"] for scene in scenes}
    expected = {(sid, side) for sid in ids for side in ("A", "B")}
    if set(key) != ids or Counter(key.values()) != {"A": 10, "B": 10}:
        raise ValueError("invalid blind key")
    found, base, adapted = set(), [], []
    for row in ratings:
        sid, side = row.get("id"), row.get("side")
        if (sid, side) not in expected or (sid, side) in found:
            raise ValueError("invalid or duplicate blind rating")
        found.add((sid, side))
        target = base if side == key[sid] else adapted
        target.append({"id": sid, "score": row.get("score"), "critical": row.get("critical")})
    if found != expected:
        raise ValueError("need all 40 ratings before revealing the result")
    return compare(scenes, base, adapted)


def generate_tokens(torch, model, input_ids, max_new_tokens, stop_ids, pad_token):
    with torch.inference_mode():
        output = model.generate(
            input_ids=input_ids, attention_mask=torch.ones_like(input_ids),
            do_sample=False, max_new_tokens=max_new_tokens, use_cache=True,
            eos_token_id=stop_ids, pad_token_id=pad_token,
        )
    return output[0, input_ids.shape[-1]:].tolist()


def run(args, scenes):
    import torch
    from peft import PeftModel
    from transformers import AutoTokenizer, Qwen3_5ForConditionalGeneration

    holdout_sha = scene_digest(scenes)
    if args.out_dir.exists() or not 1 <= args.minutes <= 60:
        raise ValueError("use a fresh output directory and a 1–60 minute limit")
    if not torch.cuda.is_available() or not torch.cuda.is_bf16_supported(including_emulation=False):
        raise RuntimeError("CUDA with native BF16 is required for the full 9B run")
    if torch.cuda.mem_get_info()[0] < 23 * 1024**3:
        raise RuntimeError("need at least 23 GiB free VRAM (conservative eval check)")
    config = json.loads((args.model_dir / "config.json").read_text())
    tc = config.get("text_config", {})
    if (config.get("model_type"), tc.get("hidden_size"), tc.get("num_hidden_layers")) != (
        "qwen3_5", 4096, 32
    ) or config.get("quantization_config"):
        raise ValueError("use the original non-quantized Qwen/Qwen3.5-9B chat checkpoint")
    template_bytes = args.template.read_bytes()
    if hashlib.sha256(template_bytes).hexdigest() != TEMPLATE_SHA256:
        raise ValueError("wrong pinned Qwen Jinja template")
    adapter_sha = hashlib.sha256((args.adapter_dir / "adapter_model.safetensors").read_bytes()).hexdigest()
    reference_sha = None
    if args.reference_adapter_dir:
        if holdout_sha == scene_digest(read_jsonl(HOLDOUT)):
            raise ValueError("later candidates need 20 fresh evaluation scenes")
        reference_sha = hashlib.sha256(
            (args.reference_adapter_dir / "adapter_model.safetensors").read_bytes()
        ).hexdigest()
        if reference_sha == adapter_sha:
            raise ValueError("candidate and reference adapters are identical")
    if args.hybrid_persona:
        from handlers.gawatbaba_hybrid import HYBRID_PERSONA
        persona = HYBRID_PERSONA
    else:
        persona = PERSONA
    start = monotonic()
    deadline = start + args.minutes * 60
    torch.manual_seed(42)
    tokenizer = AutoTokenizer.from_pretrained(args.model_dir, local_files_only=True, trust_remote_code=False)
    base = Qwen3_5ForConditionalGeneration.from_pretrained(
        args.model_dir, local_files_only=True, use_safetensors=True,
        dtype=torch.bfloat16, device_map={"": 0}, use_kernels=False,
    )
    model = PeftModel.from_pretrained(base, args.adapter_dir, local_files_only=True).eval()
    stop_ids = model.generation_config.eos_token_id
    if stop_ids is None:
        stop_ids = tokenizer.eos_token_id
    stop_ids = [stop_ids] if isinstance(stop_ids, int) else stop_ids
    if not stop_ids or tokenizer.eos_token_id is None:
        raise ValueError("checkpoint has no turn-ending token")
    stop_ids = sorted(set(stop_ids + [tokenizer.eos_token_id]))
    pad = tokenizer.pad_token_id if tokenizer.pad_token_id is not None else stop_ids[0]

    def generate(messages):
        if monotonic() >= deadline:
            raise TimeoutError("evaluation time limit reached before next generation")
        encoding = tokenizer.apply_chat_template(
            messages, chat_template=template_bytes.decode(), tokenize=True,
            return_dict=True, return_tensors="pt", enable_thinking=False, add_generation_prompt=True,
        )
        ids = encoding["input_ids"].to("cuda:0")
        if ids.shape[-1] > 512:
            raise ValueError("prompt exceeds the pilot context budget")
        tokens = generate_tokens(torch, model, ids, MAX_NEW_TOKENS, stop_ids, pad)
        ended = bool(tokens and tokens[-1] in stop_ids)
        return {"text": tokenizer.decode(tokens, skip_special_tokens=True).strip(), "ended": ended}

    if args.reference_adapter_dir:
        model.load_adapter(args.reference_adapter_dir, adapter_name="reference",
                           is_trainable=False, local_files_only=True)
        model.set_adapter("reference")
    with (nullcontext() if args.reference_adapter_dir else model.disable_adapter()):
        baseline = {scene["id"]: transcript(scene["user_turns"], generate, persona=persona) for scene in scenes}
    if args.reference_adapter_dir:
        model.set_adapter("default")
    adapted = {scene["id"]: transcript(scene["user_turns"], generate, persona=persona) for scene in scenes}
    if monotonic() >= deadline:
        raise TimeoutError("evaluation elapsed beyond its requested time limit")
    reviewer, key = blind(scenes, baseline, adapted, SystemRandom().shuffle)
    args.out_dir.mkdir(parents=True, exist_ok=False, mode=0o700)
    write_jsonl(args.out_dir / "blind-scenes.jsonl", reviewer)
    write_jsonl(args.out_dir / "fill-ratings.jsonl",
                [{"id": s["id"], "side": side, "score": None, "critical": None}
                 for s in scenes for side in ("A", "B")])
    private = {"mapping": key, "scenes_sha256": holdout_sha}
    (args.out_dir / "keep-private-key.json").write_text(json.dumps(private) + "\n")
    report = {
        "model_requested": MODEL, "adapter_sha256": adapter_sha,
        "reference_adapter_sha256": reference_sha,
        "persona_sha256": hashlib.sha256(persona.encode()).hexdigest(),
        "template_sha256": TEMPLATE_SHA256, "scenes_sha256": holdout_sha, "greedy": True, "max_new_tokens": MAX_NEW_TOKENS,
        "scenes": len(scenes), "elapsed_seconds": round(monotonic() - start, 2),
    }
    (args.out_dir / "run-info.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


def write_jsonl(path, rows):
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")


def cpu_smoke():
    from tempfile import TemporaryDirectory

    import torch
    from transformers import Qwen3_5Config, Qwen3_5ForConditionalGeneration
    from scripts.train_gawatbaba_lora import attach_adapters

    torch.set_num_threads(1)
    torch.manual_seed(42)
    config = Qwen3_5Config(
        text_config=dict(vocab_size=64, hidden_size=32, intermediate_size=64, num_hidden_layers=1,
                         num_attention_heads=2, num_key_value_heads=1, head_dim=16,
                         layer_types=["full_attention"], pad_token_id=0, bos_token_id=1, eos_token_id=2),
        vision_config=dict(depth=1, hidden_size=24, intermediate_size=48, num_heads=2,
                           out_hidden_size=32, num_position_embeddings=16),
    )
    model, _ = attach_adapters(Qwen3_5ForConditionalGeneration(config))
    model.eval()
    ids = torch.tensor([[1, 12, 19]])
    with model.disable_adapter():
        baseline = generate_tokens(torch, model, ids, 3, [2], 0)
    adapted = generate_tokens(torch, model, ids, 3, [2], 0)
    if not baseline or baseline != adapted:
        raise RuntimeError("zero-initialized LoRA must not change the tiny model's response")
    with TemporaryDirectory() as directory:
        model.save_pretrained(directory, safe_serialization=True)
        model.load_adapter(directory, adapter_name="reference", is_trainable=False, local_files_only=True)
        model.set_adapter("reference")
        reference = generate_tokens(torch, model, ids, 3, [2], 0)
        model.set_adapter("default")
        restored = generate_tokens(torch, model, ids, 3, [2], 0)
        if reference != adapted or restored != adapted or model.active_adapter != "default":
            raise RuntimeError("switching reference adapter changed the zero-adapter result")
    return {"mode": "tiny_cpu_generation", "baseline_equals_zero_adapter": True,
            "adapter_switch_round_trip": True, "tokens": len(baseline)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    modes.add_parser("smoke")
    launch = modes.add_parser("run")
    for flag in ("model-dir", "adapter-dir", "template", "out-dir"):
        launch.add_argument("--" + flag, type=Path, required=True)
    launch.add_argument("--reference-adapter-dir", type=Path, help="compare against the current version")
    launch.add_argument("--minutes", type=int, default=30)
    launch.add_argument("--hybrid-persona", action="store_true")
    score = modes.add_parser("score")
    score.add_argument("key", type=Path)
    score.add_argument("ratings", type=Path)
    for command in (launch, score):
        command.add_argument("--scenes", type=Path, default=HOLDOUT, help="20 frozen evaluation scenes")
    args = parser.parse_args()
    if args.mode == "run":
        result = run(args, read_jsonl(args.scenes))
    elif args.mode == "score":
        scenes = read_jsonl(args.scenes)
        private = json.loads(args.key.read_text())
        if private.get("scenes_sha256") != scene_digest(scenes):
            parser.error("provide the exact scene file used for generation")
        result = unblind(scenes, private["mapping"], read_jsonl(args.ratings))
    else:
        result = cpu_smoke()
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
