"""
MTP-1 — Fine-tuned Gemma allocator: head-to-head benchmark.
===========================================================

Runs the *fine-tuned* Gemma-2b LoRA model (the real MTP-1 thesis model) on the
demo dataset and scores it on the one axis that is fairly comparable to the four
already-scored baselines (Gemma3 / Llama2 / Mixtral2 / DeepSeekR1):

  * **Service selection** — did it dispatch the right services (police /
    ambulance / fire)?  Per-service precision / recall / F1 + exact-set match,
    scored against ``demo_dataset.json``'s ground-truth ``services`` list.
  * **Output quality** — because the model emits free-form text, we also measure
    how *well-formed* that text is: recognized-service rate, hallucinated-unit
    rate (e.g. "BIKEMOBIL", "Unit_Number_1"), training-schema leakage, and
    Resource_Count-vs-list consistency.

Why not a single macro-F1 leaderboard row?  The fine-tuned model does not emit an
incident *class* or per-service *counts*, and it runs on a different dataset
(demo_dataset.json: accident/crime/fire/medical + a service *list*) than
``Models Predictions.csv`` (normal/injury/accident + unit *counts*).  Forcing it
into that table would be misleading, so the four baselines' service-selection is
shown as a clearly-labelled REFERENCE (measured on their own 200-case set).

Runs locally on Apple-Silicon MPS / CUDA / CPU — no API, no quota.  Reads only;
writes only into this mtp1_eval/ folder.

Usage:
    python mtp1_eval/benchmark_finetuned.py            # 50 demo calls
    python mtp1_eval/benchmark_finetuned.py --n 200    # more calls = tighter numbers
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent            # .../PSAP
OUT = Path(__file__).resolve().parent                    # .../PSAP/mtp1_eval
sys.path.insert(0, str(ROOT / "frontend"))
sys.path.insert(0, str(ROOT / "call_agent_system"))

DEMO = ROOT / "frontend" / "demo_dataset.json"
BASELINE_CSV = ROOT.parent / "resource-allocation" / "Models Predictions.csv"
BASELINES = ["Gemma3", "Llama2", "Mixtral2", "DeepSeekR1"]
SERVICES = ["police", "ambulance", "fire"]

# demo_dataset ground-truth service names -> our 3 canonical services
GT_MAP = {"police": "police", "ambulance": "ambulance",
          "fire": "fire", "fire_truck": "fire"}

# keywords used to recognise a service in the model's free-form output
SERVICE_KEYWORDS = {
    "police": ["police", "patrol", "cop", "law enforcement", "pcr", "swat"],
    "ambulance": ["ambulance", "paramedic", "medic", "ems", "medical unit",
                  "medical team", "emt"],
    "fire": ["fire", "engine", "brigade", "hazmat"],
}
# markers that reveal the model dumping its fine-tuning template instead of answering
LEAK_MARKERS = ["incident_description", "call_received", "response_received",
                "incident_outcome", "incident_status", "call_handled_by",
                "response_handled_by"]


# --------------------------------------------------------------------------- #
# parsing the fine-tuned model's free-form output
# --------------------------------------------------------------------------- #
def _services_in(text: str) -> set[str]:
    low = text.lower()
    return {svc for svc, kws in SERVICE_KEYWORDS.items() if any(k in low for k in kws)}


def parse_output(text: str) -> dict:
    """Turn one raw model output into a predicted service-set + quality flags."""
    low = text.lower()
    schema_leak = any(m in low for m in LEAK_MARKERS)

    # find the "Resources_Assigned: ..." payload if present
    ra = None
    for line in text.splitlines():
        if line.strip().lower().startswith("resources_assigned"):
            ra = line.split(":", 1)[1].strip() if ":" in line else ""
            break

    scan = ra if ra else text
    services = _services_in(scan)

    # token-level hallucination check (only meaningful when we found the list)
    tokens, hallucinated = [], []
    if ra:
        for tok in re.split(r"[,;]", ra):
            t = re.sub(r"\(.*?\)", "", tok).strip()          # drop "(1)" counts
            if not t:
                continue
            tokens.append(t)
            if not _services_in(t):
                hallucinated.append(t)

    m = re.search(r"resource_count\s*:\s*(\d+)", text, re.I)
    rc = int(m.group(1)) if m else None
    count_mismatch = rc is not None and bool(tokens) and rc != len(tokens)

    well_formed = bool(services) and not schema_leak and not hallucinated
    return {
        "services": services,
        "schema_leak": schema_leak,
        "hallucinated": hallucinated,
        "n_tokens": len(tokens),
        "count_mismatch": bool(count_mismatch),
        "well_formed": well_formed,
    }


# --------------------------------------------------------------------------- #
# scoring
# --------------------------------------------------------------------------- #
def prf(pred: np.ndarray, true: np.ndarray) -> tuple[float, float, float]:
    """Micro precision/recall/F1 for one binary service column across calls."""
    tp = float(((pred == 1) & (true == 1)).sum())
    fp = float(((pred == 1) & (true == 0)).sum())
    fn = float(((pred == 0) & (true == 1)).sum())
    p = tp / (tp + fp) if (tp + fp) else 0.0
    r = tp / (tp + fn) if (tp + fn) else 0.0
    f = 2 * p * r / (p + r) if (p + r) else 0.0
    return p, r, f


def service_matrix_from_baseline(rows: list[dict], model: str):
    """Baseline predicted / true service-presence matrices (count>0 => selected)."""
    pred = np.array([[1 if float(row[f"{model}_{s}"]) > 0.5 else 0 for s in SERVICES]
                     for row in rows], int)
    true = np.array([[1 if float(row[f"true_{s}"]) > 0.5 else 0 for s in SERVICES]
                     for row in rows], int)
    return pred, true


def score_block(pred: np.ndarray, true: np.ndarray) -> dict:
    per = {}
    fs = []
    for i, svc in enumerate(SERVICES):
        p, r, f = prf(pred[:, i], true[:, i])
        per[svc] = {"precision": round(p, 3), "recall": round(r, 3), "f1": round(f, 3)}
        fs.append(f)
    exact = float((pred == true).all(axis=1).mean())
    inter = (pred & true).sum(axis=1)
    union = (pred | true).sum(axis=1)
    jacc = float(np.mean(np.where(union > 0, inter / np.maximum(union, 1), 1.0)))
    return {"per_service": per, "macro_f1": round(float(np.mean(fs)), 3),
            "exact_set_match": round(exact, 3), "mean_jaccard": round(jacc, 3)}


def md_table(headers: list[str], rows: list[list]) -> str:
    out = ["| " + " | ".join(headers) + " |",
           "| " + " | ".join("---" for _ in headers) + " |"]
    for r in rows:
        out.append("| " + " | ".join(str(x) for x in r) + " |")
    return "\n".join(out)


# --------------------------------------------------------------------------- #
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=50, help="how many demo calls to run")
    args = ap.parse_args()

    import local_allocator as local
    ready, msg = local.check_requirements()
    if not ready:
        sys.exit("Not ready: " + msg)

    demo = json.loads(DEMO.read_text())[: args.n]
    print(f"Loading fine-tuned model and scoring {len(demo)} demo calls "
          f"(this runs the model {len(demo)}x — a few minutes on MPS)…")
    alloc = local.FineTunedAllocator()
    print("Loaded:", alloc.info(), "\n")

    pred_rows, true_rows, percall, flags = [], [], [], []
    for i, c in enumerate(demo, 1):
        raw = alloc.generate(c["clean_conversation"]).strip()
        parsed = parse_output(raw)
        gt = {GT_MAP.get(s, s) for s in c["extracted_info"].get("services", [])}
        gt &= set(SERVICES)

        pred_rows.append([1 if s in parsed["services"] else 0 for s in SERVICES])
        true_rows.append([1 if s in gt else 0 for s in SERVICES])
        flags.append(parsed)
        percall.append({
            "call_id": c["call_id"],
            "true_services": "|".join(sorted(gt)),
            "pred_services": "|".join(sorted(parsed["services"])),
            "well_formed": parsed["well_formed"],
            "schema_leak": parsed["schema_leak"],
            "hallucinated": "|".join(parsed["hallucinated"]),
            "count_mismatch": parsed["count_mismatch"],
        })
        print(f"  [{i}/{len(demo)}] call {c['call_id']}: "
              f"pred={sorted(parsed['services']) or '∅'} true={sorted(gt) or '∅'}"
              f"{'  ⚠leak' if parsed['schema_leak'] else ''}"
              f"{'  ⚠halluc' if parsed['hallucinated'] else ''}")

    ft_pred = np.array(pred_rows, int)
    ft_true = np.array(true_rows, int)
    ft = score_block(ft_pred, ft_true)

    n = len(demo)
    quality = {
        "well_formed_rate": round(np.mean([f["well_formed"] for f in flags]), 3),
        "hallucinated_unit_rate": round(np.mean([bool(f["hallucinated"]) for f in flags]), 3),
        "schema_leak_rate": round(np.mean([f["schema_leak"] for f in flags]), 3),
        "count_mismatch_rate": round(np.mean([f["count_mismatch"] for f in flags]), 3),
        "no_service_rate": round(np.mean([1 - int(bool(f["services"])) for f in flags]), 3),
    }

    # baseline reference (service-selection on their own 200-case dataset)
    baseline_scores = {}
    if BASELINE_CSV.exists():
        with open(BASELINE_CSV, newline="") as fh:
            rows = list(csv.DictReader(fh))
        for m in BASELINES:
            p, t = service_matrix_from_baseline(rows, m)
            baseline_scores[m] = score_block(p, t)

    # ---- write per-call CSV ------------------------------------------------ #
    with open(OUT / "mtp1_finetuned_percall.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(percall[0].keys()))
        w.writeheader(); w.writerows(percall)

    # ---- markdown report --------------------------------------------------- #
    L = [f"# MTP-1 — Fine-tuned Gemma allocator benchmark ({n} demo calls)\n",
         "The fine-tuned Gemma-2b LoRA model (the actual MTP-1 thesis model) was run "
         "locally and scored on **service selection** — the only axis fairly comparable "
         "to the four baselines, since it emits neither an incident class nor unit "
         "counts.\n",
         "## 1. Fine-tuned model — service selection\n",
         md_table(["service", "precision", "recall", "f1"],
                  [[s, ft["per_service"][s]["precision"], ft["per_service"][s]["recall"],
                    ft["per_service"][s]["f1"]] for s in SERVICES]),
         f"\n- **Macro-F1:** {ft['macro_f1']}  ·  **Exact service-set match:** "
         f"{ft['exact_set_match']}  ·  **Mean Jaccard:** {ft['mean_jaccard']}\n",
         "## 2. Fine-tuned model — output quality (free-form text)\n",
         md_table(["metric", "value"], [[k, v] for k, v in quality.items()]),
         "\n*well_formed = names a real service, no schema leak, no hallucinated unit.*\n"]

    if baseline_scores:
        L += ["## 3. Reference — baselines' service selection\n",
              "> ⚠️ Measured on the separate 200-case `Models Predictions.csv` "
              "(different cases + label scheme), so treat as a reference band, not a "
              "same-rows comparison.\n",
              md_table(["model", "police_f1", "ambulance_f1", "fire_f1",
                        "macro_f1", "exact_set_match"],
                       [[m, baseline_scores[m]["per_service"]["police"]["f1"],
                         baseline_scores[m]["per_service"]["ambulance"]["f1"],
                         baseline_scores[m]["per_service"]["fire"]["f1"],
                         baseline_scores[m]["macro_f1"],
                         baseline_scores[m]["exact_set_match"]] for m in BASELINES]
                       + [["**Fine-tuned Gemma-2b**",
                           ft["per_service"]["police"]["f1"],
                           ft["per_service"]["ambulance"]["f1"],
                           ft["per_service"]["fire"]["f1"],
                           f"**{ft['macro_f1']}**", ft["exact_set_match"]]])]

    L.append("\n*Reads only; wrote mtp1_finetuned_report.md + mtp1_finetuned_percall.csv.*\n")
    (OUT / "mtp1_finetuned_report.md").write_text("\n".join(L), encoding="utf-8")

    # ---- console summary --------------------------------------------------- #
    print("\n" + "=" * 60)
    print(f"Fine-tuned Gemma — service selection  (n={n})")
    print(f"  macro-F1={ft['macro_f1']}  exact-set-match={ft['exact_set_match']}  "
          f"jaccard={ft['mean_jaccard']}")
    print("Output quality:", quality)
    if baseline_scores:
        print("\nBaseline macro-F1 (reference, separate dataset):")
        for m in BASELINES:
            print(f"  {m:12s} {baseline_scores[m]['macro_f1']}")
    print("\nWrote: mtp1_finetuned_report.md, mtp1_finetuned_percall.csv")


if __name__ == "__main__":
    main()
