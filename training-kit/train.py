"""
Fine-tune google/gemma-2b-it (LoRA) on your split, then score it honestly.

    python train.py

Runs on CUDA, Apple MPS, or CPU. Writes the adapter to `build/adapter/` and metrics to
`build/metrics.json` — metrics only, no rows, so the metrics file is safe to share.

Four things here are deliberate, and they are the four things the original PSAP
fine-tune got wrong (it emitted valid output on 0.7% of its own training data):

  1. **Prompt-token masking.** Loss is computed on the response only (`labels=-100`
     across the prompt). Training on prompt+response dilutes the signal that the
     response should be the terse schema, and the model learns to narrate instead.
  2. **A real held-out test set**, built by prep.py, that the model never sees.
  3. **LoRA r=16 across all attention + MLP projections.** r=8 on attention alone was
     too little capacity to override gemma-it's strong prose prior.
  4. **Macro-F1 reported next to accuracy, and both next to the majority baseline.**
     Accuracy alone on an imbalanced target flatters a model that has learned nothing.
"""
from __future__ import annotations

import json
import random
import re
import time
from collections import Counter

import torch
from transformers import AutoTokenizer, AutoModelForCausalLM
from peft import LoraConfig, get_peft_model

import config as C

DEV = ("cuda" if torch.cuda.is_available()
       else "mps" if torch.backends.mps.is_available() else "cpu")


def load(split: str) -> list[dict]:
    p = C.OUT / f"{split}.jsonl"
    if not p.exists():
        raise SystemExit("Run `python audit.py` then `python prep.py` first.")
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def target_str(r: dict) -> str:
    """The schema the model must emit — one line per target, in config order."""
    parts = []
    for name in C.COLUMNS["targets"]:
        v = r[name]
        parts.append(f"{name}: {', '.join(v) if isinstance(v, list) else v}")
    return "\n".join(parts)


def parse(gen: str) -> dict:
    out = {}
    for name in C.COLUMNS["targets"]:
        m = re.search(rf"{re.escape(name)}\s*:\s*(.+)", gen)
        if not m:
            continue
        val = m.group(1).strip().upper()
        out[name] = (sorted({t.strip() for t in re.split(r"[,/;|]", val) if t.strip()})
                     if name in C.MULTI_LABEL_TARGETS else val)
    return out


def macro_f1(truth: list[str], pred: list[str]) -> float:
    classes = set(truth)
    fs = []
    for c in classes:
        tp = sum(t == c and p == c for t, p in zip(truth, pred))
        fp = sum(t != c and p == c for t, p in zip(truth, pred))
        fn = sum(t == c and p != c for t, p in zip(truth, pred))
        pr = tp / (tp + fp) if tp + fp else 0.0
        rc = tp / (tp + fn) if tp + fn else 0.0
        fs.append(2 * pr * rc / (pr + rc) if pr + rc else 0.0)
    return sum(fs) / len(fs) if fs else 0.0


def main() -> None:
    tr, te = load("train"), load("test")
    print(f"device {DEV} · train {len(tr)} · test {len(te)}")

    tok = AutoTokenizer.from_pretrained(C.BASE_MODEL)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token

    model = AutoModelForCausalLM.from_pretrained(
        C.BASE_MODEL, torch_dtype=torch.bfloat16 if DEV != "cpu" else torch.float32)
    model.gradient_checkpointing_enable()
    model.enable_input_require_grads()
    model = get_peft_model(model, LoraConfig(
        r=C.LORA_R, lora_alpha=2 * C.LORA_R, lora_dropout=0.05, bias="none",
        task_type="CAUSAL_LM",
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj",
                        "gate_proj", "up_proj", "down_proj"])).to(DEV)
    model.print_trainable_parameters()

    # ---- pre-tokenize with prompt masking (the fix that matters most) ----
    examples = []
    for r in tr:
        p_ids = tok(C.PROMPT.format(text=r["text"]), add_special_tokens=True)["input_ids"]
        t_ids = tok(target_str(r), add_special_tokens=False)["input_ids"] + [tok.eos_token_id]
        ids = (p_ids + t_ids)[:C.MAX_LEN]
        labels = ([-100] * len(p_ids) + t_ids)[:C.MAX_LEN]   # loss on the response only
        examples.append((torch.tensor(ids), torch.tensor(labels)))

    opt = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad],
                            lr=C.LEARNING_RATE)
    accum, t0 = 8, time.time()
    for ep in range(C.EPOCHS):
        model.train()
        random.Random(ep).shuffle(examples)
        tot = 0.0
        opt.zero_grad()
        for i, (ids, labels) in enumerate(examples):
            loss = model(input_ids=ids.unsqueeze(0).to(DEV),
                         labels=labels.unsqueeze(0).to(DEV)).loss / accum
            loss.backward()
            tot += loss.item() * accum
            if (i + 1) % accum == 0:
                opt.step()
                opt.zero_grad()
        opt.step()
        opt.zero_grad()
        print(f"  epoch {ep+1}/{C.EPOCHS}  loss {tot/len(examples):.3f}  "
              f"({time.time()-t0:.0f}s)", flush=True)

    model.save_pretrained(str(C.OUT / "adapter"))
    tok.save_pretrained(str(C.OUT / "adapter"))
    print(f"adapter saved. Generating on {len(te)} held-out rows…", flush=True)

    # ---- evaluate ----
    model.eval()
    preds, fmt_ok = [], 0
    with torch.no_grad():
        for r in te:
            enc = tok(C.PROMPT.format(text=r["text"]), return_tensors="pt").to(DEV)
            out = model.generate(**enc, max_new_tokens=64, do_sample=False,
                                 pad_token_id=tok.pad_token_id)
            gen = tok.decode(out[0][enc["input_ids"].shape[1]:], skip_special_tokens=True)
            p = parse(gen)
            fmt_ok += len(p) == len(C.COLUMNS["targets"])
            preds.append(p)

    primary = C.PRIMARY_TARGET
    maj = Counter(r[primary] for r in tr).most_common(1)[0][0]

    metrics = {
        "base_model": C.BASE_MODEL,
        "n_train": len(tr), "n_test": len(te), "epochs": C.EPOCHS, "lora_r": C.LORA_R,
        "format_valid_rate": round(fmt_ok / len(te), 3),
        "train_secs": round(time.time() - t0),
        "targets": {},
    }
    for name in C.COLUMNS["targets"]:
        if name in C.MULTI_LABEL_TARGETS:
            tp = sum(len(set(r[name]) & set(p.get(name, []))) for r, p in zip(te, preds))
            fp = sum(len(set(p.get(name, [])) - set(r[name])) for r, p in zip(te, preds))
            fn = sum(len(set(r[name]) - set(p.get(name, []))) for r, p in zip(te, preds))
            pr = tp / (tp + fp) if tp + fp else 0.0
            rc = tp / (tp + fn) if tp + fn else 0.0
            metrics["targets"][name] = {
                "micro_f1": round(2 * pr * rc / (pr + rc) if pr + rc else 0.0, 3)}
        else:
            truth = [r[name] for r in te]
            pred = [p.get(name, "") for p in preds]
            acc = sum(t == p for t, p in zip(truth, pred)) / len(te)
            base = sum(t == maj for t in truth) / len(te) if name == primary else None
            m = {"accuracy": round(acc, 3), "macro_f1": round(macro_f1(truth, pred), 3)}
            if base is not None:
                m["majority_baseline"] = round(base, 3)
                m["margin_over_baseline"] = round(acc - base, 3)
            metrics["targets"][name] = m

    (C.OUT / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")

    print("\n" + "=" * 66)
    print("HELD-OUT RESULTS")
    print("=" * 66)
    print(f"format valid : {metrics['format_valid_rate']:.3f}  "
          f"(the model emitted the schema this often)")
    for name, m in metrics["targets"].items():
        print(f"\n{name}")
        for k, v in m.items():
            print(f"  {k:<22} {v}")
    p = metrics["targets"][primary]
    if "margin_over_baseline" in p and p["margin_over_baseline"] <= 0.05:
        print(f"\n  WARNING: {primary} beats the majority baseline by only "
              f"{p['margin_over_baseline']:+.3f}. The model has learned little.")
    print(f"\nwrote {C.OUT / 'metrics.json'} — metrics only, no rows. Safe to share.")


if __name__ == "__main__":
    main()
