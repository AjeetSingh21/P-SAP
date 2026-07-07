"""
MTP-1 Resource Allocation — real accuracy benchmark.
====================================================

Scores the four allocator models in "Models Predictions.csv" against the
ground truth already in that file. Produces:
  * incident-type classification metrics (accuracy, per-class P/R/F1, macro-F1,
    one-vs-rest ROC-AUC) + confusion matrices,
  * per-service unit-count regression (MAE, RMSE, exact-match),
  * a safety-aware view (under- vs over-dispatch, coverage rate),
  * a leaderboard CSV, a markdown report, and PNG charts.

Read-only on the source data; writes only into this mtp1_eval/ folder. No
backend file is touched.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

OUT = Path(__file__).resolve().parent
# Relative to the repo so it works on any machine (Windows D:\ path removed in
# the Mac migration). resource-allocation (MTP-1) sits next to this call-agent repo.
SRC = OUT.parent.parent / "resource-allocation" / "Models Predictions.csv"
MODELS = ["Gemma3", "Llama2", "Mixtral2", "DeepSeekR1"]
CLASSES = ["normal", "injury", "accident"]        # index 0,1,2 == true_incident
SERVICES = ["police", "ambulance", "fire"]
# Safety weights: missing a needed unit is far worse than sending a spare one.
W_UNDER, W_OVER = 5.0, 1.0


def to_md(df: pd.DataFrame, index: bool = True) -> str:
    """Render a DataFrame as a GitHub markdown table (no tabulate dependency)."""
    d = df.reset_index() if index else df.copy()
    cols = [str(c) for c in d.columns]
    out = ["| " + " | ".join(cols) + " |",
           "| " + " | ".join("---" for _ in cols) + " |"]
    for _, r in d.iterrows():
        out.append("| " + " | ".join(str(v) for v in r.tolist()) + " |")
    return "\n".join(out)


def _auc_ovr(scores: np.ndarray, positive: np.ndarray) -> float:
    """One-vs-rest ROC-AUC via Mann-Whitney U with tie handling. NaN if degenerate."""
    pos = scores[positive]
    neg = scores[~positive]
    if len(pos) == 0 or len(neg) == 0:
        return float("nan")
    order = np.argsort(scores, kind="mergesort")
    ranks = np.empty(len(scores), float)
    ranks[order] = np.arange(1, len(scores) + 1)
    # average ranks for ties
    s_sorted = scores[order]
    i = 0
    while i < len(s_sorted):
        j = i
        while j + 1 < len(s_sorted) and s_sorted[j + 1] == s_sorted[i]:
            j += 1
        if j > i:
            ranks[order[i:j + 1]] = (i + 1 + j + 1) / 2.0
        i = j + 1
    n_pos, n_neg = len(pos), len(neg)
    sum_ranks_pos = ranks[positive].sum()
    return (sum_ranks_pos - n_pos * (n_pos + 1) / 2.0) / (n_pos * n_neg)


def classification_metrics(df: pd.DataFrame, model: str) -> dict:
    prob = df[[f"{model}_prob_{c}" for c in CLASSES]].to_numpy(float)
    pred = prob.argmax(axis=1)
    true = df["true_incident"].to_numpy(int)

    acc = float((pred == true).mean())
    cm = np.zeros((3, 3), int)
    for t, p in zip(true, pred):
        cm[t, p] += 1

    f1s, precs, recs = [], [], []
    for c in range(3):
        tp = cm[c, c]
        fp = cm[:, c].sum() - tp
        fn = cm[c, :].sum() - tp
        prec = tp / (tp + fp) if (tp + fp) else 0.0
        rec = tp / (tp + fn) if (tp + fn) else 0.0
        f1 = 2 * prec * rec / (prec + rec) if (prec + rec) else 0.0
        precs.append(prec); recs.append(rec); f1s.append(f1)

    aucs = [_auc_ovr(prob[:, c], true == c) for c in range(3)]
    macro_auc = float(np.nanmean(aucs))

    return {"accuracy": acc, "macro_f1": float(np.mean(f1s)),
            "macro_auc": macro_auc, "confusion": cm,
            "per_class": {CLASSES[c]: {"precision": precs[c], "recall": recs[c],
                                       "f1": f1s[c], "auc": aucs[c]} for c in range(3)}}


def regression_metrics(df: pd.DataFrame, model: str) -> dict:
    out = {}
    all_abs, under_units, over_units, covered, total = [], 0, 0, 0, 0
    for svc in SERVICES:
        pred = np.clip(np.rint(df[f"{model}_{svc}"].to_numpy(float)), 0, None)
        true = df[f"true_{svc}"].to_numpy(float)
        diff = pred - true
        mae = float(np.abs(diff).mean())
        rmse = float(np.sqrt((diff ** 2).mean()))
        exact = float((pred == true).mean())
        out[svc] = {"mae": mae, "rmse": rmse, "exact_match": exact}
        all_abs.append(np.abs(diff))
        under_units += float(np.clip(true - pred, 0, None).sum())
        over_units += float(np.clip(pred - true, 0, None).sum())
        covered += int((pred >= true).sum())
        total += len(true)
    out["overall_mae"] = float(np.concatenate(all_abs).mean())
    out["coverage_rate"] = covered / total          # fraction of (case,service) where enough units sent
    out["safety_cost"] = (W_UNDER * under_units + W_OVER * over_units) / len(df)  # per-call
    out["under_units_total"] = under_units
    out["over_units_total"] = over_units
    return out


def main() -> None:
    df = pd.read_csv(SRC)
    n = len(df)
    rows, cls_all, reg_all = [], {}, {}
    for m in MODELS:
        cls = classification_metrics(df, m)
        reg = regression_metrics(df, m)
        cls_all[m], reg_all[m] = cls, reg
        rows.append({
            "model": m,
            "incident_accuracy": cls["accuracy"],
            "incident_macro_f1": cls["macro_f1"],
            "incident_macro_auc": cls["macro_auc"],
            "units_overall_mae": reg["overall_mae"],
            "police_mae": reg["police"]["mae"],
            "ambulance_mae": reg["ambulance"]["mae"],
            "fire_mae": reg["fire"]["mae"],
            "coverage_rate": reg["coverage_rate"],
            "safety_cost_per_call": reg["safety_cost"],
        })

    board = pd.DataFrame(rows).sort_values("incident_macro_f1", ascending=False).reset_index(drop=True)
    board.index += 1
    board.to_csv(OUT / "mtp1_benchmark_results.csv")

    # ---- charts -------------------------------------------------------------
    # 1) model comparison: accuracy + macro-F1
    fig, ax = plt.subplots(figsize=(7, 4))
    x = np.arange(len(board)); w = 0.38
    ax.bar(x - w / 2, board["incident_accuracy"], w, label="Accuracy")
    ax.bar(x + w / 2, board["incident_macro_f1"], w, label="Macro-F1")
    ax.set_xticks(x); ax.set_xticklabels(board["model"]); ax.set_ylim(0, 1)
    ax.set_title(f"Incident-type classification (n={n})"); ax.legend()
    for i, (a, f) in enumerate(zip(board["incident_accuracy"], board["incident_macro_f1"])):
        ax.text(i - w / 2, a + .02, f"{a:.2f}", ha="center", fontsize=8)
        ax.text(i + w / 2, f + .02, f"{f:.2f}", ha="center", fontsize=8)
    fig.tight_layout(); fig.savefig(OUT / "chart_classification.png", dpi=130); plt.close(fig)

    # 2) per-service MAE
    fig, ax = plt.subplots(figsize=(7, 4))
    x = np.arange(len(board)); w = 0.26
    for k, svc in enumerate(SERVICES):
        ax.bar(x + (k - 1) * w, board[f"{svc}_mae"], w, label=svc)
    ax.set_xticks(x); ax.set_xticklabels(board["model"])
    ax.set_title("Unit-count error per service (MAE — lower is better)"); ax.legend()
    fig.tight_layout(); fig.savefig(OUT / "chart_unit_mae.png", dpi=130); plt.close(fig)

    # 3) confusion matrix for the best model
    best = board.iloc[0]["model"]
    cm = cls_all[best]["confusion"]
    fig, ax = plt.subplots(figsize=(4.6, 4.2))
    im = ax.imshow(cm, cmap="Blues")
    ax.set_xticks(range(3)); ax.set_yticks(range(3))
    ax.set_xticklabels(CLASSES); ax.set_yticklabels(CLASSES)
    ax.set_xlabel("predicted"); ax.set_ylabel("true")
    ax.set_title(f"Confusion matrix — {best}")
    for i in range(3):
        for j in range(3):
            ax.text(j, i, cm[i, j], ha="center", va="center",
                    color="white" if cm[i, j] > cm.max() / 2 else "black")
    fig.tight_layout(); fig.savefig(OUT / "chart_confusion_best.png", dpi=130); plt.close(fig)

    # ---- markdown report ----------------------------------------------------
    lines = [f"# MTP-1 Resource Allocation — Benchmark ({n} cases)\n",
             "Scored from `Models Predictions.csv` (model predictions vs. ground truth). "
             "No model was re-run; these are the recorded predictions.\n",
             "## Leaderboard (ranked by macro-F1)\n",
             to_md(board.round(3))]
    lines.append("\n## Incident-type classification (per class)\n")
    for m in MODELS:
        lines.append(f"\n### {m}")
        pc = cls_all[m]["per_class"]
        t = pd.DataFrame(pc).T[["precision", "recall", "f1", "auc"]].round(3)
        lines.append(to_md(t))
    lines.append("\n## Safety view (under- vs over-dispatch)\n")
    safe = pd.DataFrame({m: {"coverage_rate": reg_all[m]["coverage_rate"],
                             "under_units_total": reg_all[m]["under_units_total"],
                             "over_units_total": reg_all[m]["over_units_total"],
                             "safety_cost_per_call": reg_all[m]["safety_cost"]}
                         for m in MODELS}).T.round(3)
    lines.append(to_md(safe))
    lines.append(f"\n*Safety cost = ({W_UNDER}×missing units + {W_OVER}×spare units) per call; "
                 "coverage = share of (case × service) where enough units were sent.*\n")
    (OUT / "mtp1_benchmark_report.md").write_text("\n".join(lines), encoding="utf-8")

    # ---- console summary ----------------------------------------------------
    pd.set_option("display.width", 200)
    print(f"MTP-1 benchmark on {n} cases\n")
    print(board.round(3).to_string())
    print(f"\nBest by macro-F1: {best}")
    print("Wrote: mtp1_benchmark_results.csv, mtp1_benchmark_report.md, "
          "chart_classification.png, chart_unit_mae.png, chart_confusion_best.png")


if __name__ == "__main__":
    main()
