"""Properly re-fine-tune google/gemma-2b-it (LoRA) on the shared split.

Fixes every flaw of the original failed run:
  * 794 training rows (not 141)   * real held-out test set
  * PROMPT-TOKEN MASKING in the loss (labels=-100 on the prompt) <- the key fix
  * more epochs, higher LoRA rank (r=16), q/k/v/o/gate/up/down targets

Task:  "Incident: {desc}\n\nResponse:\n"  ->
       "Nature: {NATURE}\nVehicle_Count: {N}\nVehicles: {codes}"

Then generate on the held-out test set and score nature / count / vehicles,
plus format-validity (the original model scored 0.7% here).
"""
from __future__ import annotations
import json, os, re, time
from pathlib import Path
# base weights are cached but the HF token is stale -> load from cache, no network
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
import torch
from transformers import AutoTokenizer, AutoModelForCausalLM
from peft import LoraConfig, get_peft_model

HERE = Path(__file__).resolve().parent
BASE = "google/gemma-2b-it"
# Gemma's sentencepiece tokenizer isn't in the base cache; it ships in the
# existing adapter dir (same as frontend/local_allocator.py does it).
TOK_DIR = "/Users/prishakanodia/Desktop/PSAP/PSAP II/PSAP/gemma_psap_finetuned"
DEV = "mps" if torch.backends.mps.is_available() else "cpu"
EPOCHS = int(os.environ.get("GEMMA_EPOCHS", 3))
ACCUM, LR = 8, 2e-4
MAX_TRAIN = int(os.environ.get("GEMMA_MAX_TRAIN", 0))   # 0 = all (smoke-test hook)
MAX_TEST = int(os.environ.get("GEMMA_MAX_TEST", 0))
PROMPT = "Incident: {desc}\n\nResponse:\n"


def target_str(r):
    return (f"Nature: {r['nature']}\nVehicle_Count: {r['count']}\n"
            f"Vehicles: {', '.join(r['vehicles'])}")


def load(split):
    return [json.loads(l) for l in (HERE / f"{split}.jsonl").read_text().splitlines() if l]


def main():
    tok = AutoTokenizer.from_pretrained(TOK_DIR)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token
    model = AutoModelForCausalLM.from_pretrained(BASE, torch_dtype=torch.bfloat16)
    model.gradient_checkpointing_enable()
    model.enable_input_require_grads()
    lora = LoraConfig(r=16, lora_alpha=32, lora_dropout=0.05, bias="none",
                      task_type="CAUSAL_LM",
                      target_modules=["q_proj", "k_proj", "v_proj", "o_proj",
                                      "gate_proj", "up_proj", "down_proj"])
    model = get_peft_model(model, lora).to(DEV)
    model.print_trainable_parameters()

    tr = load("train")
    if MAX_TRAIN:
        tr = tr[:MAX_TRAIN]
    # pre-tokenize with prompt masking
    examples = []
    for r in tr:
        p_ids = tok(PROMPT.format(desc=r["desc"]), add_special_tokens=True)["input_ids"]
        t_ids = tok(target_str(r), add_special_tokens=False)["input_ids"] + [tok.eos_token_id]
        ids = p_ids + t_ids
        labels = [-100] * len(p_ids) + t_ids           # <-- prompt-token masking
        examples.append((torch.tensor(ids), torch.tensor(labels)))

    opt = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=LR)
    t0 = time.time()
    for ep in range(EPOCHS):
        model.train()
        import random; random.Random(ep).shuffle(examples)
        tot = 0.0; opt.zero_grad()
        for i, (ids, labels) in enumerate(examples):
            ids, labels = ids.unsqueeze(0).to(DEV), labels.unsqueeze(0).to(DEV)
            loss = model(input_ids=ids, labels=labels).loss / ACCUM
            loss.backward(); tot += loss.item() * ACCUM
            if (i + 1) % ACCUM == 0:
                opt.step(); opt.zero_grad()
        opt.step(); opt.zero_grad()
        print(f"  epoch {ep+1}/{EPOCHS}  loss {tot/len(examples):.3f}  ({time.time()-t0:.0f}s)", flush=True)

    model.save_pretrained(str(HERE / "gemma_adapter"))
    print(f"adapter saved ({time.time()-t0:.0f}s). Generating on held-out test…", flush=True)

    # ---- eval: generate on held-out test ----
    LAB = json.loads((HERE / "labels.json").read_text())
    known_nat = set(LAB["nature2id"])
    te = load("test")
    if MAX_TEST:
        te = te[:MAX_TEST]
    model.eval()
    rows_out, samples = [], []
    fmt_ok = 0
    with torch.no_grad():
        for j, r in enumerate(te):
            ids = tok(PROMPT.format(desc=r["desc"]), return_tensors="pt").to(DEV)
            out = model.generate(**ids, max_new_tokens=48, do_sample=False,
                                 pad_token_id=tok.pad_token_id)
            gen = tok.decode(out[0][ids["input_ids"].shape[1]:], skip_special_tokens=True)
            mnat = re.search(r"Nature:\s*(.+)", gen)
            mcnt = re.search(r"Vehicle_Count:\s*(\d+)", gen)
            mveh = re.search(r"Vehicles:\s*(.+)", gen)
            pnat = (mnat.group(1).strip().upper() if mnat else "")
            pcnt = int(mcnt.group(1)) if mcnt else None
            pveh = set()
            if mveh:
                pveh = {t.strip().upper() for t in re.split(r"[,/]", mveh.group(1)) if t.strip()}
            valid = bool(mnat and mcnt)
            fmt_ok += valid
            rows_out.append((r["nature"], pnat, r["count"], pcnt, set(r["vehicles"]), pveh))
            if j < 8:
                samples.append({"desc": r["desc"][:120], "truth": target_str(r),
                                "gen": gen.strip()[:160]})

    n = len(te)
    nat_acc = sum(t == p for t, p, *_ in rows_out) / n
    # macro-F1 over true nature classes
    labs = {t for t, *_ in rows_out}
    fs = []
    for c in labs:
        tp = sum(t == c and p == c for t, p, *_ in rows_out)
        fp = sum(t != c and p == c for t, p, *_ in rows_out)
        fn = sum(t == c and p != c for t, p, *_ in rows_out)
        pr = tp / (tp + fp) if tp + fp else 0.0
        rc = tp / (tp + fn) if tp + fn else 0.0
        fs.append(2 * pr * rc / (pr + rc) if pr + rc else 0.0)
    nat_f1 = sum(fs) / len(fs) if fs else 0.0
    cnt_ok = [(ct, cp) for _, _, ct, cp, *_ in rows_out if cp is not None]
    cnt_acc = sum(a == b for a, b in cnt_ok) / n
    cnt_mae = (sum(abs(a - b) for a, b in cnt_ok) / len(cnt_ok)) if cnt_ok else None
    vtp = sum(len(tv & pv) for *_, tv, pv in rows_out)
    vfp = sum(len(pv - tv) for *_, tv, pv in rows_out)
    vfn = sum(len(tv - pv) for *_, tv, pv in rows_out)
    vp = vtp / (vtp + vfp) if vtp + vfp else 0.0
    vr = vtp / (vtp + vfn) if vtp + vfn else 0.0
    veh_f1 = 2 * vp * vr / (vp + vr) if vp + vr else 0.0
    pred_in_vocab = sum(p in known_nat for _, p, *_ in rows_out) / n

    metrics = {"model": f"gemma-2b-it LoRA r16 (prompt-masked, 794 rows, {EPOCHS}ep)",
               "n_test": n, "format_valid_rate": round(fmt_ok / n, 3),
               "nature_acc": round(nat_acc, 3), "nature_macro_f1": round(nat_f1, 3),
               "nature_pred_in_vocab": round(pred_in_vocab, 3),
               "count_acc": round(cnt_acc, 3),
               "count_mae": round(cnt_mae, 3) if cnt_mae is not None else None,
               "vehicles_micro_f1": round(veh_f1, 3),
               "train_secs": round(time.time() - t0)}
    (HERE / "gemma_metrics.json").write_text(json.dumps(metrics, indent=2))
    (HERE / "gemma_samples.json").write_text(json.dumps(samples, indent=2))
    print("\nGEMMA HELD-OUT:", json.dumps(metrics))
    print("\nSAMPLES:")
    for s in samples[:5]:
        print(" TRUTH:", s["truth"].replace("\n", " | "))
        print(" GEN  :", s["gen"].replace("\n", " | "), "\n")


if __name__ == "__main__":
    main()
