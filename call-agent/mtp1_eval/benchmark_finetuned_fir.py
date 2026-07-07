"""
MTP-1 — Fine-tuned Gemma allocator: CORRECT (on-task) evaluation.
=================================================================

The fine-tuned Gemma-2b LoRA model was trained (see resource-allocation/preprocessing.ipynb)
on **FIR_Dataset_Cleaned.csv** (141 Delhi-Police road-accident FIR reports) with:

    prompt   = "Incident Description: {Incident_Description}\n\nResponse:\n"
    target   = "Vehicle_Count: {Vehicle_Count}\nVehicles_Assigned: {Vehicles_Assigned}"

i.e. its real task is **extracting the vehicle count + vehicle types from an FIR
narrative** — NOT dispatching police/ambulance/fire.  The earlier service-selection
benchmark (`benchmark_finetuned.py`) therefore graded it on the wrong task with the
wrong prompt.  This script evaluates it *on its actual task, with its actual prompt*:

  * **Format validity** — does it emit the `Vehicle_Count:` / `Vehicles_Assigned:` schema?
  * **Vehicle_Count** — exact-match accuracy and mean absolute error.
  * **Vehicles_Assigned** — normalised vehicle-type word F1 (registration plates /
    digits stripped, since those are un-learnable memorisation) + exact match.

IMPORTANT — no held-out set existed: the model was trained on all 141 rows with no
train/test split, so scores here measure **training-set fit / memorisation**, not
generalisation.  A clean generalisation test needs FIRs the model never saw.

Runs locally (MPS/CUDA/CPU); reads only; writes only into mtp1_eval/.

Usage:
    python mtp1_eval/benchmark_finetuned_fir.py            # all 141 FIRs
    python mtp1_eval/benchmark_finetuned_fir.py --n 20     # quick check
"""
from __future__ import annotations

import argparse
import csv
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "frontend"))

FIR_CANDIDATES = [
    ROOT.parent / "resource-allocation" / "DATA" / "FIR_Dataset_Cleaned.csv",
    ROOT.parent / "resource-allocation" / "FIR_Dataset_Cleaned.csv",
]

# region/state codes and filler that are not vehicle types
STOP = {"and", "the", "no", "vehicle", "vehicles", "assigned", "count"}


def build_fir_prompt(description: str) -> str:
    """The EXACT prompt the model was fine-tuned on."""
    return f"Incident Description: {description}\n\nResponse:\n"


def parse_pred(text: str) -> tuple[int | None, str | None]:
    vc = None
    m = re.search(r"vehicle_count\s*:\s*(\d+)", text, re.I)
    if m:
        vc = int(m.group(1))
    va = None
    m = re.search(r"vehicles_assigned\s*:\s*(.+)", text, re.I)
    if m:
        va = m.group(1).splitlines()[0].strip()
    return vc, va


def type_words(s: str | None) -> set[str]:
    """Vehicle-type words only: lowercase, drop digits/plates/punctuation."""
    if not s:
        return set()
    s = re.sub(r"[^a-zA-Z ,]", " ", s.lower())      # kill digits & punctuation
    words = re.split(r"[ ,]+", s)
    return {w for w in words if len(w) >= 3 and w not in STOP}


def f1(pred: set[str], true: set[str]) -> float:
    if not pred and not true:
        return 1.0
    if not pred or not true:
        return 0.0
    tp = len(pred & true)
    p, r = tp / len(pred), tp / len(true)
    return 2 * p * r / (p + r) if (p + r) else 0.0


def load_fir() -> list[dict]:
    for p in FIR_CANDIDATES:
        if p.exists():
            with open(p, newline="", encoding="utf-8") as fh:
                return list(csv.DictReader(fh)), p
    sys.exit("FIR_Dataset_Cleaned.csv not found in: "
             + " | ".join(str(p) for p in FIR_CANDIDATES))


def md_table(headers, rows):
    out = ["| " + " | ".join(headers) + " |",
           "| " + " | ".join("---" for _ in headers) + " |"]
    for r in rows:
        out.append("| " + " | ".join(str(x) for x in r) + " |")
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=141, help="how many FIRs to score")
    args = ap.parse_args()

    import local_allocator as local
    ready, msg = local.check_requirements()
    if not ready:
        sys.exit("Not ready: " + msg)

    data, src = load_fir()
    data = data[: args.n]
    print(f"Loaded {len(data)} FIRs from {src}")
    print("Loading fine-tuned model (correct training prompt this time)…")
    alloc = local.FineTunedAllocator()
    print("Loaded:", alloc.info(), "\n")

    n = len(data)
    fmt_ok = vc_correct = 0
    vc_abs, va_f1s, va_exact = [], [], 0
    percall = []
    for i, row in enumerate(data, 1):
        desc = (row.get("Incident_Description") or "").strip()
        true_vc_raw = (row.get("Vehicle_Count") or "").strip()
        true_va = (row.get("Vehicles_Assigned") or "").strip()
        try:
            true_vc = int(float(true_vc_raw))
        except ValueError:
            true_vc = None

        raw = alloc.complete(build_fir_prompt(desc))
        pvc, pva = parse_pred(raw)

        valid = pvc is not None and bool(pva)
        fmt_ok += int(valid)
        if pvc is not None and true_vc is not None:
            vc_abs.append(abs(pvc - true_vc))
            if pvc == true_vc:
                vc_correct += 1
        # only score vehicle-word-F1 when the ground truth actually has type words
        # (many FIR rows are pure registration plates -> no learnable vehicle type)
        tw_true = type_words(true_va)
        wf = f1(type_words(pva), tw_true) if tw_true else None
        if wf is not None:
            va_f1s.append(wf)
        if pva and tw_true and type_words(pva) == tw_true:
            va_exact += 1

        percall.append({
            "row": i, "true_vehicle_count": true_vc, "pred_vehicle_count": pvc,
            "true_vehicles": true_va, "pred_vehicles": pva or "",
            "format_valid": valid,
            "vehicles_word_f1": "" if wf is None else round(wf, 3),
            "raw_output": raw.replace("\n", "\\n")[:400],
        })
        if i <= 3:
            print(f"  --- RAW model output for FIR {i} ---\n{raw[:400]}\n  ---")
        mark = "" if valid else "  ⚠bad-format"
        print(f"  [{i}/{n}] count true={true_vc} pred={pvc} | "
              f"veh_f1={'-' if wf is None else round(wf,2)}{mark}")

    vc_exact_rate = vc_correct / n
    vc_mae = sum(vc_abs) / len(vc_abs) if vc_abs else float("nan")
    mean_va_f1 = sum(va_f1s) / len(va_f1s) if va_f1s else float("nan")
    quality = {
        "format_valid_rate": round(fmt_ok / n, 3),
        "vehicle_count_exact_match": round(vc_exact_rate, 3),
        "vehicle_count_mae": round(vc_mae, 3),
        "vehicles_word_f1_mean": round(mean_va_f1, 3),
        "vehicles_exact_typeset_match": round(va_exact / n, 3),
    }

    with open(OUT / "mtp1_finetuned_fir_percall.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(percall[0].keys()))
        w.writeheader(); w.writerows(percall)

    L = [f"# MTP-1 — Fine-tuned Gemma on its ACTUAL task: FIR vehicle extraction (n={n})\n",
         "The model was fine-tuned on `FIR_Dataset_Cleaned.csv` (141 Delhi-Police accident "
         "FIRs) to read an incident description and output `Vehicle_Count` + "
         "`Vehicles_Assigned`. It is evaluated here **with its training prompt** on that "
         "same task.\n",
         "> ⚠️ No train/test split existed, so these numbers measure **training-set fit / "
         "memorisation**, not generalisation to unseen FIRs.\n",
         "## Results\n",
         md_table(["metric", "value"], [[k, v] for k, v in quality.items()]),
         "\n- **format_valid_rate** — emitted the `Vehicle_Count:`/`Vehicles_Assigned:` schema.",
         "- **vehicle_count_exact_match / mae** — numeric vehicle count vs ground truth.",
         "- **vehicles_word_f1** — overlap of vehicle-type words (registration plates & "
         "digits stripped, as those are pure memorisation).\n",
         "*Reads only; wrote mtp1_finetuned_fir_report.md + mtp1_finetuned_fir_percall.csv.*\n"]
    (OUT / "mtp1_finetuned_fir_report.md").write_text("\n".join(L), encoding="utf-8")

    print("\n" + "=" * 60)
    print(f"Fine-tuned Gemma on its REAL task (FIR vehicle extraction, n={n}):")
    for k, v in quality.items():
        print(f"  {k:32s} {v}")
    print("\nWrote: mtp1_finetuned_fir_report.md, mtp1_finetuned_fir_percall.csv")


if __name__ == "__main__":
    main()
