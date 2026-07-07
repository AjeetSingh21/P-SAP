"""
MTP-2 Call Agent — REAL (measured) evaluation of the incident extractor.
=======================================================================

The shipped 80-combo study is *simulated*: the extractor never reads the
conversation, it perturbs the ground truth by a fixed profile accuracy. This
script runs the extractor for REAL on a sample of calls using the Gemini API
(the free-tier key in .env), scores it against the ground-truth labels, and
compares it to the simulated numbers so the "simulated vs measured" gap is
visible.

It also reports a LENIENT score alongside the backend's STRICT exact-match
score, because strict matching undercounts real accuracy (e.g. "a parking
area" != "parking area").

Read-only on the backend and the dataset; imports the backend the same way the
frontend does (sys.path) and writes only into this mtp2_eval/ folder. No
backend file is modified.

Usage:
    python mtp2_eval/measure.py --n 40 --delay 4.5
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

REPO_ROOT = Path(__file__).resolve().parent.parent          # D:/PSAP/PSAP
BACKEND = REPO_ROOT / "call_agent_system"
DEMO = REPO_ROOT / "frontend" / "demo_dataset.json"
OUT = Path(__file__).resolve().parent

sys.path.insert(0, str(BACKEND))
from call_agent.config import REQUIRED_FIELDS, CRITICAL_FIELDS   # noqa: E402
from call_agent.extractor import InformationExtractor            # noqa: E402
from call_agent.llm.gemini import GeminiFlashLLM                 # noqa: E402
from data.dataset import load_dataset                            # noqa: E402
from evaluation.metrics import score_call                        # noqa: E402  (STRICT scorer)
from call_agent.llm import get_llm                                # noqa: E402


class _GeminiModel(GeminiFlashLLM):
    """Frontend/eval adapter: run the real extractor on a chosen Gemini model
    (e.g. a lighter variant with its own free-tier allowance). Overrides only
    the model id on the instance — the backend class is left untouched."""
    def __init__(self, model_id: str, **kw):
        super().__init__(**kw)
        self._model = model_id


# --------------------------------------------------------------------------
# Load API key from .env (same logic as the frontend)
# --------------------------------------------------------------------------
def load_env_keys() -> None:
    envf = REPO_ROOT / ".env"
    if not envf.exists():
        return
    for line in envf.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip().strip('"').strip("'")
        if k and k not in os.environ:
            os.environ[k] = v


# --------------------------------------------------------------------------
# LENIENT matcher (companion to the backend's strict _eq)
# --------------------------------------------------------------------------
_STOP = {"a", "an", "the", "at", "in", "on", "near", "of", "our", "my", "to", "is"}
_ENUM_FIELDS = {"type", "severity", "emotion"}
_LIST_FIELDS = {"services", "hazards"}


def _tokens(s: str) -> set:
    return {t for t in re.sub(r"[^a-z0-9 ]", " ", str(s).lower()).split() if t and t not in _STOP}


def _int_of(v):
    m = re.findall(r"-?\d+", str(v))
    return int(m[0]) if m else None


def _lenient_field(field: str, pred, gt) -> bool:
    if field in _ENUM_FIELDS:                       # closed vocab -> exact
        return str(pred).strip().lower() == str(gt).strip().lower()
    if field == "victims":
        pi, gi = _int_of(pred), _int_of(gt)
        if pi is not None and gi is not None:
            return pi == gi
        return str(pred).strip().lower() == str(gt).strip().lower()
    if field in _LIST_FIELDS:
        a = set(map(str, pred)) if isinstance(pred, list) else ({str(pred)} if pred else set())
        b = set(map(str, gt)) if isinstance(gt, list) else ({str(gt)} if gt else set())
        if not a and not b:
            return True
        if a == b:
            return True
        jac = len(a & b) / len(a | b) if (a | b) else 1.0
        return jac >= 0.5
    # location (free text): subset either way, or token Jaccard >= 0.5
    a, b = _tokens(pred), _tokens(gt)
    if not a or not b:
        return str(pred).strip().lower() == str(gt).strip().lower()
    if a <= b or b <= a:
        return True
    return len(a & b) / len(a | b) >= 0.5


def score_lenient(pred: dict, gt: dict) -> dict:
    per = {f: _lenient_field(f, pred.get(f), gt.get(f)) for f in REQUIRED_FIELDS}
    return {"per_field": per,
            "critical_ok": all(per[f] for f in CRITICAL_FIELDS),
            "overall_acc": sum(per.values()) / len(per)}


# --------------------------------------------------------------------------
# Sampling + running
# --------------------------------------------------------------------------
def stratified_sample(calls, n, seed=42):
    by_type = {}
    for c in calls:
        by_type.setdefault(c.extracted_info.get("type"), []).append(c)
    rng = np.random.default_rng(seed)
    per = max(1, n // max(1, len(by_type)))
    picked = []
    for t, group in sorted(by_type.items()):
        idx = rng.permutation(len(group))[:per]
        picked.extend(group[i] for i in idx)
    picked = picked[:n]
    picked.sort(key=lambda c: c.call_id)
    return picked


def run_real(calls, delay, ex, early_stop=True):
    """Run real extraction. Returns a list of {call, pred, ok}. With early_stop
    (cloud/quota backends) it halts after 2 consecutive failures so we don't
    grind through an exhausted daily limit; local backends set early_stop=False."""
    results = []
    consec = 0
    for i, c in enumerate(calls):
        pred, err = None, None
        for attempt in range(2):
            try:
                pred = ex.extract(c.clean_conversation)
                break
            except Exception as e:  # noqa: BLE001 (rate limit / transient)
                err = e
                time.sleep(min(20.0, delay * (attempt + 1)))
        if pred is None:
            results.append({"call": c, "pred": {f: None for f in REQUIRED_FIELDS}, "ok": False})
            consec += 1
            print(f"  [{i+1}/{len(calls)}] call {c.call_id}: FAILED ({str(err)[:90]})")
            if early_stop and consec >= 2:
                print("  Two failures in a row — likely the daily free limit. Stopping early.")
                break
        else:
            results.append({"call": c, "pred": pred, "ok": True})
            consec = 0
            print(f"  [{i+1}/{len(calls)}] call {c.call_id}: ok "
                  f"(type={pred.get('type')}, loc={pred.get('location')})")
        time.sleep(delay)
    return results


def run_simulated(calls, sim_llm):
    ex = InformationExtractor(sim_llm)
    out = []
    for c in calls:
        out.append(ex.extract(c.clean_conversation,
                              ground_truth=c.extracted_info,
                              noisy=c.is_noisy,
                              asr_wer=float(c.asr_metrics.get("wer", 0.0))))
    return out


# --------------------------------------------------------------------------
# Aggregation
# --------------------------------------------------------------------------
def aggregate(preds, gts, scorer):
    tsr, acc, per = [], [], {f: [] for f in REQUIRED_FIELDS}
    for p, g in zip(preds, gts):
        sc = scorer(p, g)
        tsr.append(int(sc["critical_ok"]))
        acc.append(sc["overall_acc"])
        for f, ok in sc["per_field"].items():
            per[f].append(int(ok))
    return {"tsr": float(np.mean(tsr)), "accuracy": float(np.mean(acc)),
            "per_field": {f: float(np.mean(v)) for f, v in per.items()}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=40, help="sample size")
    ap.add_argument("--delay", type=float, default=4.5, help="seconds between real API calls")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--model", default="gemini-2.5-flash-lite",
                    help="Gemini model id (only used when --backend gemini)")
    ap.add_argument("--backend", default="gemini",
                    help="gemini | gemma3_7b | llama2_7b | mistral_7b "
                         "(the *_7b options run locally via Ollama, no quota)")
    args = ap.parse_args()

    load_env_keys()
    if not os.environ.get("GEMINI_API_KEY"):
        sys.exit("GEMINI_API_KEY not found in environment or .env")

    calls = load_dataset(path=str(DEMO))
    sample = stratified_sample(calls, args.n, seed=args.seed)
    gts = [c.extracted_info for c in sample]

    # Choose the real backend: cloud Gemini (quota) or a local Ollama model.
    if args.backend == "gemini":
        real_llm = _GeminiModel(args.model, mode="real")
        sim_llm = GeminiFlashLLM(mode="simulated", seed=args.seed)
        model_label = f"Gemini {args.model}"
        early_stop = True
    else:
        real_llm = get_llm(args.backend, mode="real")
        sim_llm = get_llm(args.backend, mode="simulated", seed=args.seed)
        model_label = f"{args.backend} (local via Ollama)"
        early_stop = False

    print(f"Sampled {len(sample)} calls (stratified by type). "
          f"Running REAL extraction on {model_label} (~{args.delay}s/call)…")

    real_ex = InformationExtractor(real_llm)
    results = run_real(sample, args.delay, real_ex, early_stop=early_stop)
    ok_items = [r for r in results if r["ok"]]
    fails = sum(1 for r in results if not r["ok"])
    if not ok_items:
        sys.exit("No successful real extractions (quota?). Try again later or a different model.")

    n_ok = len(ok_items)
    ok_calls = [r["call"] for r in ok_items]
    ok_real_preds = [r["pred"] for r in ok_items]
    ok_gts = [c.extracted_info for c in ok_calls]
    print(f"Successful real calls: {n_ok} (failed/skipped: {len(sample) - n_ok}). "
          "Running simulated extraction on the SAME calls for comparison…")
    sim_preds = run_simulated(ok_calls, sim_llm)

    real_strict = aggregate(ok_real_preds, ok_gts, score_call)
    real_lenient = aggregate(ok_real_preds, ok_gts, score_lenient)
    sim_strict = aggregate(sim_preds, ok_gts, score_call)

    # ---- summary table ------------------------------------------------------
    summ = pd.DataFrame({
        "Simulated (as-shipped)": {"Task success": sim_strict["tsr"], "Accuracy": sim_strict["accuracy"]},
        "REAL — strict match":    {"Task success": real_strict["tsr"], "Accuracy": real_strict["accuracy"]},
        "REAL — lenient match":   {"Task success": real_lenient["tsr"], "Accuracy": real_lenient["accuracy"]},
    }).T
    summ.to_csv(OUT / "mtp2_measured_summary.csv")

    # ---- per-call detail (all attempted calls, including failures) ----------
    rows = []
    for r in results:
        c, rp = r["call"], r["pred"]
        sc = score_call(rp, c.extracted_info)
        scl = score_lenient(rp, c.extracted_info)
        rows.append({"call_id": c.call_id, "ok": r["ok"],
                     "gt_type": c.extracted_info.get("type"),
                     "pred_type": rp.get("type"),
                     "gt_location": c.extracted_info.get("location"),
                     "pred_location": rp.get("location"),
                     "strict_task_ok": sc["critical_ok"],
                     "lenient_task_ok": scl["critical_ok"],
                     "strict_acc": round(sc["overall_acc"], 3),
                     "lenient_acc": round(scl["overall_acc"], 3)})
    pd.DataFrame(rows).to_csv(OUT / "mtp2_measured_percall.csv", index=False)

    # ---- charts -------------------------------------------------------------
    labels = ["Simulated", "Real (strict)", "Real (lenient)"]
    tsr_vals = [sim_strict["tsr"], real_strict["tsr"], real_lenient["tsr"]]
    acc_vals = [sim_strict["accuracy"], real_strict["accuracy"], real_lenient["accuracy"]]
    fig, ax = plt.subplots(figsize=(7, 4))
    x = np.arange(3); w = 0.38
    ax.bar(x - w / 2, tsr_vals, w, label="Task success")
    ax.bar(x + w / 2, acc_vals, w, label="Accuracy")
    ax.set_xticks(x); ax.set_xticklabels(labels); ax.set_ylim(0, 1)
    ax.set_title(f"Simulated vs measured — MTP-2 extractor (n={n_ok})"); ax.legend()
    for i, (tv, av) in enumerate(zip(tsr_vals, acc_vals)):
        ax.text(i - w / 2, tv + .02, f"{tv:.2f}", ha="center", fontsize=8)
        ax.text(i + w / 2, av + .02, f"{av:.2f}", ha="center", fontsize=8)
    fig.tight_layout(); fig.savefig(OUT / "chart_sim_vs_real.png", dpi=130); plt.close(fig)

    fields = list(REQUIRED_FIELDS)
    fig, ax = plt.subplots(figsize=(8, 4))
    x = np.arange(len(fields)); w = 0.4
    ax.bar(x - w / 2, [sim_strict["per_field"][f] for f in fields], w, label="Simulated")
    ax.bar(x + w / 2, [real_lenient["per_field"][f] for f in fields], w, label="Real (lenient)")
    ax.set_xticks(x); ax.set_xticklabels(fields, rotation=20); ax.set_ylim(0, 1)
    ax.set_title("Per-field accuracy: simulated vs real"); ax.legend()
    fig.tight_layout(); fig.savefig(OUT / "chart_per_field.png", dpi=130); plt.close(fig)

    # ---- markdown report ----------------------------------------------------
    def md(df):
        d = df.reset_index()
        cols = [str(c) for c in d.columns]
        out = ["| " + " | ".join(cols) + " |", "| " + " | ".join("---" for _ in cols) + " |"]
        for _, r in d.iterrows():
            out.append("| " + " | ".join(f"{v:.3f}" if isinstance(v, float) else str(v)
                                         for v in r.tolist()) + " |")
        return "\n".join(out)

    gap = sim_strict["accuracy"] - real_lenient["accuracy"]
    pf = pd.DataFrame({"simulated": sim_strict["per_field"],
                       "real_strict": real_strict["per_field"],
                       "real_lenient": real_lenient["per_field"]})
    report = [
        f"# MTP-2 Call Agent — measured vs simulated (n={n_ok})\n",
        f"Real extraction: **{model_label}** on the clean conversation. "
        f"Failed calls: {fails}.\n",
        "## Headline\n", md(summ.round(3)),
        f"\n**Simulated overestimates accuracy by ~{gap:.1%}** vs the real (lenient) measurement.\n",
        "## Per-field accuracy\n", md(pf.round(3)),
        "\n## Caveats (be honest in the thesis)\n",
        "- Ground-truth labels are the demo dataset's (partly heuristic), so this measures "
        "*agreement with those labels*, not perfect truth.\n"
        "- The dataset's 'noisy' transcript is identical to the clean text, so real robustness "
        "(clean vs noisy) cannot be measured here.\n"
        "- Sample is small (free-tier limits); treat as an indicative first measurement.\n",
    ]
    (OUT / "mtp2_measured_report.md").write_text("\n".join(report), encoding="utf-8")

    # ---- console -----------------------------------------------------------
    print("\n==== RESULTS ====")
    print(summ.round(3).to_string())
    print(f"\nSimulated - Real(lenient) accuracy gap: {gap:+.1%}")
    print(f"Successful real calls: {n_ok} · failed/skipped: {len(sample) - n_ok}")
    print("Wrote: mtp2_measured_summary.csv, mtp2_measured_percall.csv, "
          "mtp2_measured_report.md, chart_sim_vs_real.png, chart_per_field.png")


if __name__ == "__main__":
    main()
