"""Generalization + LIVE test of the re-tuned Gemma adapter.

(1) OOD eval: run the model (trained on SYNTHETIC sample1000) on REAL, untemplated
    Delhi FIR accident narratives from Police Data_Delhi.xlsx — a genuine
    out-of-distribution test. All rows are traffic accidents, so the honest
    metric is: does it still emit valid schema AND recognise it as an accident?
(2) LIVE: print real generations for a few real narratives + free-form calls I
    write, so we see it actually working, not just aggregate numbers.
"""
from __future__ import annotations
import json, re, warnings
from pathlib import Path
import os
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
warnings.filterwarnings("ignore")
import pandas as pd
import torch
from transformers import AutoTokenizer, AutoModelForCausalLM
from peft import PeftModel

HERE = Path(__file__).resolve().parent
BASE = "google/gemma-2b-it"
TOK_DIR = "/Users/prishakanodia/Desktop/PSAP/PSAP II/PSAP/gemma_psap_finetuned"
ADAPTER = str(HERE / "gemma_adapter")
POLICE = "/Users/prishakanodia/Desktop/PSAP/PSAP II/Text Analyzer/Data/Police Data_Delhi.xlsx"
DEV = "mps" if torch.backends.mps.is_available() else "cpu"
PROMPT = "Incident: {desc}\n\nResponse:\n"
ACCIDENT_LABELS = {"ACCIDENT", "ACCIDENT WITH INJURY"}
N_OOD = 200


def load_model():
    tok = AutoTokenizer.from_pretrained(TOK_DIR)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token
    base = AutoModelForCausalLM.from_pretrained(BASE, dtype=torch.bfloat16)
    model = PeftModel.from_pretrained(base, ADAPTER).to(DEV).eval()
    return tok, model


def generate(tok, model, desc: str) -> str:
    ids = tok(PROMPT.format(desc=desc), return_tensors="pt").to(DEV)
    with torch.no_grad():
        out = model.generate(**ids, max_new_tokens=48, do_sample=False,
                             pad_token_id=tok.pad_token_id)
    return tok.decode(out[0][ids["input_ids"].shape[1]:], skip_special_tokens=True).strip()


def parse(gen: str):
    mnat = re.search(r"Nature:\s*(.+)", gen)
    mcnt = re.search(r"Vehicle_Count:\s*(\d+)", gen)
    nat = mnat.group(1).strip().upper() if mnat else ""
    cnt = int(mcnt.group(1)) if mcnt else None
    return nat, cnt, bool(mnat and mcnt)


def main():
    tok, model = load_model()

    # ---------- (1) OOD on real FIR accident narratives ----------
    df = pd.read_excel(POLICE)
    df = df[df["Description"].astype(str).str.len() > 15].head(N_OOD).reset_index(drop=True)
    fmt_ok = acc_ok = 0
    cnt_abs = cnt_n = 0
    samples = []
    for i, r in df.iterrows():
        desc = str(r["Description"]).strip()
        gen = generate(tok, model, desc)
        nat, cnt, valid = parse(gen)
        fmt_ok += valid
        acc_ok += nat in ACCIDENT_LABELS
        try:
            mv = int(float(r["No. of Motorised vehicles"]))
            if cnt is not None:
                cnt_abs += abs(cnt - mv); cnt_n += 1
        except (TypeError, ValueError):
            pass
        if i < 6:
            samples.append({"real_desc": desc[:130], "pred": gen.replace("\n", " | ")[:90]})

    n = len(df)
    ood = {"n_real": n, "format_valid_rate": round(fmt_ok / n, 3),
           "recognised_as_accident_rate": round(acc_ok / n, 3),
           "count_mae_vs_motor_vehicles": round(cnt_abs / cnt_n, 3) if cnt_n else None,
           "note": "count semantics differ (dispatch units vs vehicles-in-crash) — indicative only"}
    (HERE / "ood_metrics.json").write_text(json.dumps(ood, indent=2))

    print("=== (1) OOD on REAL Delhi FIR narratives ===")
    print(json.dumps(ood, indent=2))
    print("\nreal-narrative samples:")
    for s in samples:
        print(f"  REAL: {s['real_desc']}")
        print(f"   ->   {s['pred']}\n")

    # ---------- (2) LIVE free-form calls ----------
    live_calls = [
        "There is a house on fire in the market, thick smoke everywhere and people trapped on the second floor.",
        "Two men on a motorcycle just snatched a woman's purse near the metro station and sped off.",
        "A speeding truck hit a scooter at the crossing, the rider is on the ground bleeding and not moving.",
        "My neighbours are screaming and fighting loudly, I think he is hitting her, please send someone.",
    ]
    print("=== (2) LIVE free-form emergency calls ===")
    for c in live_calls:
        gen = generate(tok, model, c)
        print(f"  CALL: {c[:90]}")
        print(f"   ->   {gen.replace(chr(10), ' | ')[:100]}\n")


if __name__ == "__main__":
    main()
