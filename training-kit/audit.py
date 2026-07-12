"""
Audit the data BEFORE training it. Run this first. It is the whole point of the kit.

A model trained on leaky data produces a number that looks like success and is not.
That failure is silent — the training loss falls, the held-out score is high, and
nothing warns you. It only surfaces later, when someone runs the model on real text
and it collapses, or when an examiner greps the training file for the label word.

This script is that grep, run in advance, on every target at once.

    python audit.py

It reads nothing but `config.py`, writes a report to `build/audit.json` +
`build/AUDIT.md`, and prints a verdict per target:

    USABLE      — train on it, report it
    LEAKY       — the answer is inside the question; any score is inflated
    DEGENERATE  — one value dominates; accuracy is meaningless, use macro-F1
    UNUSABLE    — too few rows or too many missing to learn or evaluate

Nothing here uploads, sends, or copies your data. The report it writes contains only
counts and rates — no rows — so it is safe to share.
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

import pandas as pd

import config as C


# ---------------------------------------------------------------------------
def load_data() -> pd.DataFrame:
    p = Path(C.DATA_PATH)
    if not p.exists():
        sys.exit(f"Data file not found: {p}\nSet DATA_PATH in config.py.")
    if p.suffix in {".xlsx", ".xls"}:
        df = pd.read_excel(p, sheet_name=C.SHEET)
    elif p.suffix == ".csv":
        df = pd.read_csv(p)
    elif p.suffix == ".parquet":
        df = pd.read_parquet(p)
    else:
        sys.exit(f"Unsupported file type: {p.suffix}")
    if isinstance(df, dict):                      # multi-sheet excel
        df = list(df.values())[0]
    return df


def check_columns(df: pd.DataFrame) -> None:
    """Fail loudly and specifically, rather than throwing a KeyError 200 lines later."""
    missing = []
    if C.COLUMNS["text"] not in df.columns:
        missing.append(f"text -> {C.COLUMNS['text']!r}")
    for name, col in C.COLUMNS["targets"].items():
        if col not in df.columns:
            missing.append(f"target {name!r} -> {col!r}")
    if missing:
        print("Your config.py points at columns that are not in the file.\n")
        print("  Missing:")
        for m in missing:
            print(f"    {m}")
        print(f"\n  Columns actually in the file ({len(df.columns)}):")
        for c in df.columns:
            print(f"    {c!r}  ({df[c].dtype})")
        sys.exit(1)


def split_multi(v) -> list[str]:
    return [t.strip().upper() for t in re.split(r"[,/;|]", str(v)) if t.strip()]


# ---------------------------------------------------------------------------
# the three checks that matter
# ---------------------------------------------------------------------------
def leakage_rate(text: pd.Series, labels: pd.Series, multi: bool) -> float:
    """How often does the label appear verbatim inside the input text?

    This is the check that catches a dataset whose descriptions were generated FROM
    the labels. If it is high, the model is not classifying — it is copying, and the
    score you get will not survive contact with real text.
    """
    up = text.astype(str).str.upper()
    hits = 0
    total = 0
    for t, lab in zip(up, labels):
        if lab is None or (isinstance(lab, float) and pd.isna(lab)):
            continue
        total += 1
        if multi:
            vals = split_multi(lab)
            if vals and all(v in t for v in vals):
                hits += 1
        else:
            s = str(lab).strip().upper()
            if s and s in t:
                hits += 1
    return hits / total if total else 0.0


def degeneracy(labels: pd.Series) -> tuple[float, str]:
    """What fraction is the single most common value? That's the majority baseline."""
    vc = labels.dropna().astype(str).str.strip().str.upper().value_counts()
    if vc.empty:
        return 0.0, ""
    return float(vc.iloc[0] / vc.sum()), str(vc.index[0])


def template_score(text: pd.Series) -> float:
    """Crude tell for machine-generated text: how repetitive are the openings?

    Human-written narratives start a hundred different ways. Text generated from a
    template starts the same handful of ways over and over. Not proof, but a flag.
    """
    starts = text.dropna().astype(str).str.upper().str.split().str[:4].str.join(" ")
    if starts.empty:
        return 0.0
    return float(starts.value_counts().iloc[0] / len(starts))


def duplicate_rate(text: pd.Series) -> float:
    """Exact duplicate inputs will straddle any split and inflate the held-out score."""
    t = text.dropna().astype(str).str.strip().str.upper()
    return float(1 - t.nunique() / len(t)) if len(t) else 0.0


# ---------------------------------------------------------------------------
def audit_target(name: str, col: str, df: pd.DataFrame) -> dict:
    text = df[C.COLUMNS["text"]]
    labels = df[col]
    multi = name in C.MULTI_LABEL_TARGETS

    leak = leakage_rate(text, labels, multi)
    deg, maj = degeneracy(labels)
    n_present = int(labels.notna().sum())
    n_classes = int(labels.dropna().astype(str).str.strip().str.upper().nunique())
    missing = float(labels.isna().mean())

    # rows in the rarest classes cannot be evaluated: they can't be in both splits
    vc = labels.dropna().astype(str).str.strip().str.upper().value_counts()
    evaluable = int((vc >= 5).sum())

    if n_present < 50 or missing > 0.5:
        verdict = "UNUSABLE"
        why = f"only {n_present} labelled rows ({missing:.0%} missing) — too few to train or evaluate"
    elif leak >= C.LEAKAGE_FAIL:
        verdict = "LEAKY"
        why = (f"the label appears verbatim in the input text in {leak:.0%} of rows — "
               f"a model can score well by copying, so any accuracy you get is inflated")
    elif deg >= C.DEGENERATE_FAIL:
        verdict = "DEGENERATE"
        why = (f"{deg:.0%} of rows are '{maj}' — always guessing that already scores "
               f"{deg:.0%}, so accuracy is meaningless here; report macro-F1")
    else:
        verdict = "USABLE"
        why = (f"{n_classes} classes, majority {deg:.0%}, leakage {leak:.0%} — "
               f"a real score on this target means something")

    return {
        "target": name, "column": col, "verdict": verdict, "why": why,
        "leakage_rate": round(leak, 3),
        "majority_share": round(deg, 3), "majority_value": maj,
        "n_labelled": n_present, "n_classes": n_classes,
        "n_classes_evaluable": evaluable, "missing_rate": round(missing, 3),
    }


def audit_optional(df: pd.DataFrame) -> dict:
    """The columns that feed the optimizer rather than the model.

    unit_id is the one to hope for: the vehicle a human actually sent is a free expert
    demonstration, and thousands of them are worth more than waiting for operator
    overrides to trickle in one at a time.
    """
    out = {}
    for role in ("timestamp", "latitude", "longitude", "unit_id", "hospital"):
        col = C.COLUMNS.get(role)
        if not col:
            out[role] = {"present": False}
        elif col not in df.columns:
            out[role] = {"present": False, "note": f"column {col!r} not in file"}
        else:
            s = df[col]
            out[role] = {"present": True, "column": col,
                         "non_null": int(s.notna().sum()),
                         "n_unique": int(s.nunique())}
    return out


# ---------------------------------------------------------------------------
def main() -> None:
    df = load_data()
    check_columns(df)
    text = df[C.COLUMNS["text"]]

    results = [audit_target(n, c, df) for n, c in C.COLUMNS["targets"].items()]
    corpus = {
        "n_rows": int(len(df)),
        "text_column": C.COLUMNS["text"],
        "text_missing_rate": round(float(text.isna().mean()), 3),
        "duplicate_text_rate": round(duplicate_rate(text), 3),
        "template_score": round(template_score(text), 3),
        "median_words": int(text.dropna().astype(str).str.split().str.len().median()),
    }
    report = {"corpus": corpus, "targets": results, "optional": audit_optional(df)}

    (C.OUT / "audit.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    # ---------------- print
    print("=" * 74)
    print("DATA AUDIT")
    print("=" * 74)
    print(f"rows: {corpus['n_rows']}   median length: {corpus['median_words']} words")
    print(f"duplicate input texts : {corpus['duplicate_text_rate']:.1%}")
    print(f"repeated-opening rate : {corpus['template_score']:.1%}"
          f"{'   <-- text looks templated/generated' if corpus['template_score'] > 0.2 else ''}")
    print()

    for r in results:
        icon = {"USABLE": "[OK]  ", "LEAKY": "[LEAK]", "DEGENERATE": "[DEGEN]",
                "UNUSABLE": "[DEAD]"}[r["verdict"]]
        print(f"{icon} {r['target']:<12} {r['verdict']}")
        print(f"         {r['why']}")
        print(f"         leakage {r['leakage_rate']:.0%} · majority {r['majority_share']:.0%} "
              f"· {r['n_classes']} classes ({r['n_classes_evaluable']} with enough rows to score)")
        print()

    opt = report["optional"]
    have = [k for k, v in opt.items() if v.get("present")]
    print("optimizer-relevant columns present:", ", ".join(have) if have else "none")
    if opt.get("unit_id", {}).get("present"):
        print("  -> unit_id is present. Every row is a real human dispatch decision,")
        print("     i.e. a free expert demonstration to pre-train the allocator on.")
    print()

    usable = [r["target"] for r in results if r["verdict"] == "USABLE"]
    leaky = [r["target"] for r in results if r["verdict"] == "LEAKY"]
    print("=" * 74)
    if usable:
        print(f"TRAIN AND REPORT ON : {', '.join(usable)}")
    else:
        print("TRAIN AND REPORT ON : nothing — no target survived the audit.")
    if leaky:
        print(f"DO NOT CLAIM        : {', '.join(leaky)}  (leaky — the score would be a lie)")
    print("=" * 74)
    print(f"\nwrote {C.OUT / 'audit.json'} — contains only counts and rates, no rows,")
    print("so it is safe to share without sharing the data.")


if __name__ == "__main__":
    main()
