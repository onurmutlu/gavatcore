"""Short local Qwen3.5 LoRA pilot; no rentals, downloads or deployment."""

import argparse
import hashlib
import json
import math
from pathlib import Path
import re
from time import monotonic

from scripts.check_gawatbaba_qwen import TEMPLATE_SHA256
from scripts.gawatbaba_feedback import stage
from scripts.prepare_gawatbaba_sft import HOLDOUT, SOURCE, read_jsonl, split_data, to_sft, validate

TARGET = re.compile(
    r"(?:model\.language_model|model)\.layers\.\d+\."
    r"(?:self_attn\.(?:q_proj|v_proj)|mlp\.(?:gate_proj|up_proj|down_proj))"
)
IGNORE = -100
SEQ_CAP = 256
HYBRID_SEQ_CAP = 384
MAX_STEPS = 30


def make_labels(ids, mask, *, cap=SEQ_CAP):
    if len(ids) != len(mask) or not 2 <= len(ids) <= cap or mask[0]:
        raise ValueError("invalid input length or assistant mask")
    if any(m not in (0, 1) for m in mask) or not any(mask):
        raise ValueError("assistant target mask is empty or invalid")
    return [token if keep else IGNORE for token, keep in zip(ids, mask)]


def prepare_rows(tokenizer, template, rows, *, persona=None):
    ready = []
    for row in rows:
        messages = to_sft(row)["messages"]
        if persona is not None:
            messages[0] = {"role": "system", "content": persona}
        item = tokenizer.apply_chat_template(
            messages, chat_template=template, tokenize=True, return_dict=True,
            return_assistant_tokens_mask=True, enable_thinking=False, add_generation_prompt=False,
        )
        ids, mask = item["input_ids"], item["assistant_masks"]
        labels = make_labels(ids, mask, cap=HYBRID_SEQ_CAP if persona else SEQ_CAP)
        text = tokenizer.decode([i for i, m in zip(ids, mask) if m], skip_special_tokens=False)
        parts = text.split(tokenizer.eos_token)
        replies = [m["content"].strip() for m in messages if m["role"] == "assistant"]
        if parts[-1].strip() or [part.strip() for part in parts[:-1]] != replies:
            raise ValueError(f"{row['id']}: assistant mask must contain only expected replies")
        ready.append((ids, labels))
    return ready


def attach_adapters(model):
    from peft import LoraConfig, get_peft_model
    import torch

    targets = [
        name for name, module in model.named_modules()
        if TARGET.fullmatch(name) and isinstance(module, torch.nn.Linear)
    ]
    if not targets:
        raise RuntimeError("no matching text layers for Qwen3.5 LoRA")
    kwargs = dict(r=8, lora_alpha=16, lora_dropout=0.0, bias="none", target_modules=targets)
    adapted = get_peft_model(model, LoraConfig(**kwargs))
    trainable = [name for name, p in adapted.named_parameters() if p.requires_grad]
    if not trainable or any(".lora_" not in name or ".visual." in name for name in trainable):
        raise RuntimeError("base or visual parameters are trainable")
    return adapted, len(targets)


def batch_loss(torch, model, example, device):
    ids, labels = example
    input_ids = torch.tensor([ids], dtype=torch.long, device=device)
    return model(
        input_ids=input_ids, attention_mask=torch.ones_like(input_ids),
        labels=torch.tensor([labels], dtype=torch.long, device=device), use_cache=False,
    ).loss


def validation_loss(torch, model, examples, device, expires):
    model.eval()
    total_loss, total_tokens = 0.0, 0
    with torch.no_grad():
        for example in examples:
            if monotonic() >= expires:
                raise TimeoutError("pilot time budget exhausted in validation")
            count = sum(label != IGNORE for label in example[1][1:])
            loss = batch_loss(torch, model, example, device).item()
            if not math.isfinite(loss):
                raise RuntimeError("non-finite validation loss")
            total_loss += loss * count
            total_tokens += count
    return total_loss / total_tokens


def fit_once(torch, model, training, validation, *, device, steps, expires):
    if not 1 <= steps <= min(MAX_STEPS, len(training)):
        raise ValueError("invalid step count")
    before = validation_loss(torch, model, validation, device, expires)
    model.train()
    params = [p for p in model.parameters() if p.requires_grad]
    optimizer = torch.optim.AdamW(params, lr=1e-4)
    for step, example in enumerate(training[:steps], 1):
        if monotonic() >= expires:
            raise TimeoutError("pilot time budget exhausted in training")
        optimizer.zero_grad(set_to_none=True)
        loss = batch_loss(torch, model, example, device)
        if not math.isfinite(loss.item()):
            raise RuntimeError(f"non-finite training loss at step {step}")
        loss.backward()
        torch.nn.utils.clip_grad_norm_(params, 1.0, error_if_nonfinite=True)
        optimizer.step()
    after = validation_loss(torch, model, validation, device, expires)
    return {"steps": steps, "validation_before": before, "validation_after": after}


def smoke():
    import tempfile

    import torch
    from peft import PeftModel
    from peft.utils import get_peft_model_state_dict
    from transformers import Qwen3_5Config, Qwen3_5ForConditionalGeneration

    torch.set_num_threads(1)
    torch.manual_seed(42)
    config = Qwen3_5Config(
        text_config=dict(
            vocab_size=64, hidden_size=32, intermediate_size=64,
            num_hidden_layers=1, num_attention_heads=2, num_key_value_heads=1,
            head_dim=16, layer_types=["full_attention"], pad_token_id=0,
            bos_token_id=1, eos_token_id=2,
        ),
        vision_config=dict(
            depth=1, hidden_size=24, intermediate_size=48, num_heads=2,
            out_hidden_size=32, num_position_embeddings=16,
        ),
    )
    base = Qwen3_5ForConditionalGeneration(config)
    base_state = {name: tensor.detach().clone() for name, tensor in base.state_dict().items()}
    model, targets = attach_adapters(base)
    old_adapter = {name: tensor.detach().clone() for name, tensor in get_peft_model_state_dict(model).items()}
    marker = ([1, 12, 19, 27, 2], [IGNORE, IGNORE, IGNORE, 27, 2])
    result = fit_once(
        torch, model, [marker], [marker], device="cpu", steps=1, expires=monotonic() + 60
    )
    trained = get_peft_model_state_dict(model)
    if not any(not torch.equal(t, old_adapter[name]) for name, t in trained.items()):
        raise RuntimeError("smoke did not change any adapter weights")
    with tempfile.TemporaryDirectory() as output:
        model.save_pretrained(output, safe_serialization=True)
        if not (Path(output) / "adapter_model.safetensors").is_file():
            raise RuntimeError("smoke adapter not saved")
        fresh = Qwen3_5ForConditionalGeneration(config)
        fresh.load_state_dict(base_state)
        restored = PeftModel.from_pretrained(fresh, output, local_files_only=True).eval()
        with torch.no_grad():
            old_loss = batch_loss(torch, model, marker, "cpu")
            new_loss = batch_loss(torch, restored, marker, "cpu")
            torch.testing.assert_close(old_loss, new_loss)
    print(json.dumps(
        {"mode": "synthetic_cpu_smoke", "targets": targets, "adapter_round_trip": True, **result}
    ))


def gpu_train(args):
    import torch
    from transformers import AutoTokenizer, Qwen3_5ForConditionalGeneration

    if not torch.cuda.is_available() or not torch.cuda.is_bf16_supported(including_emulation=False):
        raise RuntimeError("CUDA GPU with native BF16 support required")
    free_bytes, _ = torch.cuda.mem_get_info()
    min_gib = 27 if args.model_size == "9B" else 14
    if free_bytes < min_gib * 1024**3:
        raise RuntimeError(f"need at least {min_gib} GiB free VRAM for this conservative pilot")
    config = json.loads((args.model_dir / "config.json").read_text())
    expected = {"4B": (2560, 32), "9B": (4096, 32)}[args.model_size]
    text_config = config.get("text_config", {})
    actual = (text_config.get("hidden_size"), text_config.get("num_hidden_layers"))
    if config.get("model_type") != "qwen3_5" or actual != expected:
        raise RuntimeError("model config does not match the requested Qwen3.5 checkpoint size")
    if config.get("quantization_config"):
        raise RuntimeError("this pilot requires the original BF16 checkpoint, not quantized weights")

    t0 = monotonic()
    expires = t0 + args.minutes * 60
    torch.manual_seed(42)
    tokenizer = AutoTokenizer.from_pretrained(args.model_dir, local_files_only=True, trust_remote_code=False)
    template_bytes = args.template.read_bytes()
    if hashlib.sha256(template_bytes).hexdigest() != TEMPLATE_SHA256:
        raise ValueError("template does not match the verified TRL hash")
    template = template_bytes.decode("utf-8")
    rows = read_jsonl(SOURCE)
    holdout = read_jsonl(HOLDOUT)
    if args.extra_holdout:
        holdout += read_jsonl(args.extra_holdout)
    validate(rows, holdout)
    if args.hybrid_persona:
        from handlers.gawatbaba_hybrid import HYBRID_PERSONA
        persona = HYBRID_PERSONA
    else:
        persona = None
    feedback_report = {}
    if args.reviewed_feedback:
        train, val, feedback_report = stage(
            read_jsonl(args.reviewed_feedback), rows, holdout, steps=args.steps,
        )
    else:
        train, val = split_data(rows)
    training = prepare_rows(tokenizer, template, train, persona=persona)
    validation = prepare_rows(tokenizer, template, val, persona=persona)

    torch.cuda.reset_peak_memory_stats()
    model = Qwen3_5ForConditionalGeneration.from_pretrained(
        args.model_dir, local_files_only=True, use_safetensors=True,
        dtype=torch.bfloat16, device_map={"": 0}, use_kernels=False,
    )
    model.config.use_cache = False
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    model, targets = attach_adapters(model)
    result = fit_once(
        torch, model, training, validation, device="cuda:0", steps=args.steps, expires=expires
    )
    args.out_dir.mkdir(parents=True, exist_ok=False)
    model.save_pretrained(args.out_dir, safe_serialization=True)
    if not (args.out_dir / "adapter_model.safetensors").is_file():
        raise RuntimeError("adapter artifact not found")
    report = {
        "mode": "gpu_pilot", "model_size": args.model_size, "targets": targets,
        "persona": "hybrid-v2" if args.hybrid_persona else "original-v1",
        "max_length": HYBRID_SEQ_CAP if persona else SEQ_CAP, "elapsed_seconds": round(monotonic() - t0, 2),
        "peak_allocated_gib": round(torch.cuda.max_memory_allocated() / 1024**3, 2),
        **result,
        **feedback_report,
    }
    (args.out_dir / "pilot_metrics.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--smoke", action="store_true", help="random tiny Qwen on CPU, not real training")
    mode.add_argument("--run", action="store_true", help="use an already-running local CUDA machine")
    parser.add_argument("--model-dir", type=Path)
    parser.add_argument("--template", type=Path)
    parser.add_argument("--extra-holdout", type=Path, help="protect another frozen eval set")
    parser.add_argument("--hybrid-persona", action="store_true")
    parser.add_argument("--reviewed-feedback", type=Path, help="approved synthetic JSONL, never live chat")
    parser.add_argument("--out-dir", type=Path)
    parser.add_argument("--model-size", choices=("4B", "9B"), default="9B")
    parser.add_argument("--steps", type=int, default=20)
    parser.add_argument("--minutes", type=int, default=30)
    args = parser.parse_args()
    if args.smoke:
        smoke()
        return
    if not args.model_dir or not args.model_dir.is_dir() or not args.template or not args.template.is_file():
        parser.error("--run requires local --model-dir and verified --template")
    if not args.out_dir or args.out_dir.exists():
        parser.error("--run requires a new --out-dir")
    if not 1 <= args.steps <= MAX_STEPS or not 1 <= args.minutes <= 60:
        parser.error("steps must be 1–30; minutes must be 1–60")
    gpu_train(args)


if __name__ == "__main__":
    main()
