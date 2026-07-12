"""
Learn the dispatch policy from what real dispatchers actually sent.

    python learn_dispatch_policy.py mydata.xlsx \
        --type-col "Nature of Call" --units-col "ambulances_required" \
        --severity-col severity --victims-col victims

WHY THIS EXISTS
---------------
The dispatcher currently uses a rule someone (me) invented:

    ambulances = max(1, victims)

which is wrong, and wrong in the expensive direction. One ambulance carries more than one
patient, so a nine-casualty bus crash does not need nine ambulances — and a rule that says
it does would strip a whole district of vehicles for one incident. Nobody who has run a
control room would write that rule.

But we do not have to write it at all. Every row of a real dispatch log is a decision a
trained human already made under pressure. The policy is IN the data; it just has to be
read out. That is what this does: for each (incident type x severity x casualty band) it
looks at what was actually sent, and turns the distribution into a lookup table.

WHY A TABLE AND NOT A MODEL
---------------------------
Because "how many ambulances" must be predictable, auditable, and identical every time.
A dispatcher can be asked why three units went, and "the table says three for a critical
multi-casualty fire" is an answer. "The neural network felt like it" is not. It also keeps
the architecture honest: the language model reads the call, and a deterministic policy
decides the vehicles. The LLM never picks the ambulance.

THE PERCENTILE IS A SAFETY DECISION, NOT A STATISTICAL ONE
----------------------------------------------------------
The median is the wrong summary here. If half of all critical fires got 2 ambulances and
half got 4, the median sends 2 — and under-dispatches half the time. Under-dispatch can
kill someone; over-dispatch costs fuel. Those are not symmetric, so the table defaults to
the 75th percentile and reports what each choice would have under-served historically.
Pick the number with the cost in front of you.

Your data never leaves the machine. The output is a policy table plus counts — no rows.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
OUT = HERE / "build"
OUT.mkdir(exist_ok=True)

# Casualty bands. Raw victim counts have a long thin tail; bands are what a control room
# actually reasons in, and they keep every cell of the table populated enough to trust.
BANDS = [(0, 0, "0"), (1, 1, "1"), (2, 3, "2-3"), (4, 9, "4-9"), (10, 10_000, "10+")]

# The four operational categories the rest of the system uses. Whatever taxonomy the
# source data has (91 "Nature of Call" classes, say) gets folded into these.
#
# Matched as SUBSTRINGS, first key wins, so specific keys must precede general ones
# ("m.v.theft" before "theft"). Anything that matches nothing is DROPPED AND COUNTED,
# never guessed into a bucket — a miscategorised incident type sends the wrong service.
#
# Deliberately left unmapped, because they are not one of the four and pretending
# otherwise would pollute the table: MISCELLANEOUS (24,733 calls — the log's own
# catch-all), LOUD SPEAKER, TRAFFIC JAM, UNCLAIMED VEHICLE/PERSON/PROPERTY, LOST/FOUND,
# MISSING PERSON, UNAUTH. CONSTRUCTION, COW RELATED, MOCK DRILL.
TYPE_MAP = {
    "fire": "fire", "aag": "fire", "blaze": "fire",
    "accident": "accident", "collision": "accident", "crash": "accident",
    "building collapse": "accident",
    "m.v.theft": "crime", "theft": "crime", "robbery": "crime", "snatching": "crime",
    "quarrel": "crime", "assault": "crime", "crime": "crime", "burglary": "crime",
    "domestic violence": "crime", "murder": "crime", "riot": "crime",
    # Violent and property crime as this log actually spells it (note: the source
    # misspells "suicide" as "sucide" on some rows — both forms are matched below).
    "road rage": "crime", "eve teasing": "crime", "pick pocket": "crime",
    "stabbing": "crime", "kidnapping": "crime", "rape": "crime",
    "molestation": "crime", "stalking": "crime", "dowry": "crime",
    "women abuse": "crime", "women threat": "crime", "abuse": "crime",
    "firing": "crime", "shootout": "crime", "dacoity": "crime",
    "gambling": "crime", "excise": "crime", "drunkard": "crime",
    "violance": "crime", "violence": "crime",
    "medical": "medical", "injury": "medical", "illness": "medical",
    "heart attack": "medical", "unconscious": "medical",
    "suicide": "medical", "sucide": "medical", "dead body": "medical",
    "hurt": "medical",
}


def band(n: float) -> str:
    for lo, hi, name in BANDS:
        if lo <= n <= hi:
            return name
    return "10+"


def to_type(v) -> str | None:
    s = str(v or "").strip().lower()
    if not s or s == "nan":
        return None
    for k, t in TYPE_MAP.items():
        if k in s:
            return t
    if "accident" in s:
        return "accident"
    return None                      # unmapped -> excluded, and counted, never guessed


def read_any(p: Path) -> pd.DataFrame:
    if p.suffix.lower() in {".xlsx", ".xls"}:
        d = pd.read_excel(p)
    elif p.suffix.lower() == ".csv":
        d = pd.read_csv(p, low_memory=False)
    else:
        sys.exit(f"Cannot read {p.suffix} files.")
    d.columns = [str(c).strip() for c in d.columns]
    return d


def num(s: pd.Series) -> pd.Series:
    return pd.to_numeric(
        s.astype(str).str.extract(r"(-?\d+)", expand=False), errors="coerce")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("data")
    ap.add_argument("--type-col", required=True,
                    help="incident type / nature of call")
    ap.add_argument("--units-col", default=None,
                    help="a COUNT of units sent (one row per incident). "
                         "If your log has one row per DISPATCHED VEHICLE instead, "
                         "use --group-col and --unit-id-col.")
    ap.add_argument("--group-col", default=None,
                    help="incident id. Real CAD logs carry one row per dispatched "
                         "vehicle, so the count has to be recovered by grouping.")
    ap.add_argument("--unit-id-col", default=None,
                    help="vehicle call-sign; distinct call-signs per incident = units sent")
    ap.add_argument("--unit-kind", default="unit",
                    help="WHAT was dispatched in this log: police_vehicle, ambulance, "
                         "fire_engine. Recorded in the output so the app cannot silently "
                         "read police counts as ambulance counts.")
    ap.add_argument("--severity-col", default=None)
    ap.add_argument("--victims-col", default=None)
    ap.add_argument("--percentile", type=int, default=75,
                    help="75 = cover 75%% of historical cases (default). "
                         "Higher = safer, more vehicles.")
    args = ap.parse_args()

    if not args.units_col and not (args.group_col and args.unit_id_col):
        sys.exit("Give either --units-col (a count per incident), or "
                 "--group-col + --unit-id-col (one row per dispatched vehicle).")

    p = Path(args.data)
    if not p.exists():
        sys.exit(f"File not found: {p}")
    df = read_any(p)

    for c in [args.type_col, args.units_col, args.group_col, args.unit_id_col,
              args.severity_col, args.victims_col]:
        if c and c not in df.columns:
            print(f"Column {c!r} not in the file. Columns are:")
            for col in df.columns:
                print(f"  {col!r}")
            sys.exit(1)

    if args.group_col:
        # One row per dispatched vehicle -> collapse to one row per incident. The number
        # of DISTINCT call-signs is the number of vehicles that actually rolled; counting
        # rows instead would inflate every incident that logged a status update twice.
        n_rows = len(df)
        counts = df.groupby(args.group_col)[args.unit_id_col].nunique()
        first = df.drop_duplicates(args.group_col).set_index(args.group_col)
        df = first.loc[counts.index].copy()
        df["_units"] = counts.values
        df = df.reset_index()
        print(f"  collapsed {n_rows:,} vehicle-rows -> {len(df):,} incidents "
              f"by {args.group_col!r} (distinct {args.unit_id_col!r} per incident)")
        units = df["_units"]
    else:
        units = num(df[args.units_col])

    d = pd.DataFrame({
        "type_raw": df[args.type_col],
        "units": units,
    })
    d["severity"] = (df[args.severity_col].astype(str).str.strip().str.lower()
                     if args.severity_col else "unknown")
    d["victims"] = num(df[args.victims_col]) if args.victims_col else 0
    d["victims"] = d["victims"].fillna(0)

    n_all = len(d)
    d["type"] = d["type_raw"].map(to_type)
    unmapped = d["type"].isna().sum()
    d = d[d["type"].notna() & d["units"].notna() & (d["units"] >= 0)]
    d["band"] = d["victims"].map(band)

    print("=" * 74)
    print("LEARNING THE DISPATCH POLICY FROM REAL DECISIONS")
    print("=" * 74)
    print(f"  rows in file            : {n_all:,}")
    print(f"  usable (type + units)   : {len(d):,}")
    print(f"  dropped, type unmapped  : {unmapped:,}"
          f"{'   <- check TYPE_MAP covers your taxonomy' if unmapped > n_all * 0.3 else ''}")
    if len(d) < 50:
        sys.exit("\nToo few usable rows to learn a policy.")

    print(f"\n  units actually sent: median {d.units.median():.0f} · "
          f"p75 {d.units.quantile(.75):.0f} · p90 {d.units.quantile(.90):.0f} · "
          f"max {d.units.max():.0f}")

    # ---- the naive rule this replaces, scored against reality ----
    #
    # ONLY scorable if the log actually records casualties. Without a victims column
    # every row has victims=0, so `max(1, victims)` silently degenerates into the
    # constant rule "always send 1" — which then scores 0% over-dispatch and 0 surplus
    # vehicles, i.e. it makes the very rule we are trying to refute look FLAWLESS.
    # Printing that would be worse than printing nothing, so we refuse and say why.
    can_score_naive = args.victims_col is not None and d.victims.max() > 0
    print("\n" + "-" * 74)
    print("THE RULE WE ARE REPLACING:  ambulances = max(1, victims)")
    print("-" * 74)
    if can_score_naive:
        naive = d.victims.clip(lower=1)
        over = int((naive > d.units).sum())
        under = int((naive < d.units).sum())
        exact = int((naive == d.units).sum())
        print(f"  exactly right : {exact:,} ({exact/len(d):.0%})")
        print(f"  OVER-sent     : {over:,} ({over/len(d):.0%})  - vehicles wasted")
        print(f"  UNDER-sent    : {under:,} ({under/len(d):.0%})  - the dangerous direction")
        waste = float((naive - d.units).clip(lower=0).sum())
        print(f"  surplus vehicles it would have dispatched: {waste:,.0f}")
    else:
        under = None
        print("  NOT SCORED. This log has no casualty count, so `max(1, victims)` would")
        print("  collapse to the constant rule 'always send 1' and score a perfect 0%")
        print("  over-dispatch. That number would be an artifact of the missing column,")
        print("  not evidence, so it is withheld.")
        print()
        print("  What this log DOES establish, from what was really sent:")
        for k in (1, 2, 3):
            print(f"    incidents given {k} unit(s) : {int((d.units == k).sum()):>7,}"
                  f"  ({(d.units == k).mean():>5.1%})")
        print(f"    most ever sent to one incident: {int(d.units.max())}")
        print(f"  A rule linear in casualties would send one vehicle per victim. In "
              f"{len(d):,} real")
        print(f"  incidents the largest response ever mounted was {int(d.units.max())} "
              f"vehicles - so the linear")
        print("  rule is refuted by the shape of this distribution, not by the score above.")

    # ---- learn the table ----
    print("\n" + "-" * 74)
    print(f"LEARNED POLICY  (p{args.percentile} of what was really sent)")
    print("-" * 74)
    print(f"  {'type':<10}{'severity':<12}{'victims':<9}{'n':>7}{'median':>8}"
          f"{'  p'+str(args.percentile):>7}{'max':>6}")

    policy: dict[str, int] = {}
    detail = []
    keys = ["type", "severity", "band"]
    for k, g in d.groupby(keys, dropna=False):
        if len(g) < 5:                       # too thin to trust — fall back below
            continue
        t, sev, bd = k
        val = int(np.ceil(g.units.quantile(args.percentile / 100)))
        val = max(val, 1) if t in {"fire", "accident", "medical"} else val
        policy[f"{t}|{sev}|{bd}"] = val
        detail.append({"type": t, "severity": sev, "victims": bd, "n": int(len(g)),
                       "median": float(g.units.median()), "chosen": val,
                       "max": int(g.units.max())})

    for r in sorted(detail, key=lambda r: (r["type"], r["severity"], r["victims"])):
        print(f"  {r['type']:<10}{r['severity']:<12}{r['victims']:<9}{r['n']:>7}"
              f"{r['median']:>8.1f}{r['chosen']:>7}{r['max']:>6}")

    # Fallback for cells with too little history: by type alone.
    fallback = {t: int(np.ceil(g.units.quantile(args.percentile / 100)))
                for t, g in d.groupby("type")}
    print(f"\n  fallback by type (for combinations with <5 historical cases):")
    for t, v in sorted(fallback.items()):
        print(f"    {t:<10} {v}")

    # ---- what the chosen percentile would have under-served ----
    def lookup(row) -> int:
        return policy.get(f"{row.type}|{row.severity}|{row.band}",
                          fallback.get(row.type, 1))

    pred = d.apply(lookup, axis=1)
    u = int((pred < d.units).sum())
    o = int((pred > d.units).sum())
    print("\n" + "-" * 74)
    print(f"HOW THE LEARNED POLICY WOULD HAVE PERFORMED")
    print("-" * 74)
    print(f"  exactly right : {int((pred==d.units).sum()):,} "
          f"({(pred==d.units).mean():.0%})")
    print(f"  over-sent     : {o:,} ({o/len(d):.0%})")
    print(f"  UNDER-sent    : {u:,} ({u/len(d):.0%})   <- the number that matters")
    if under is not None:
        print(f"\n  vs the max(1, victims) rule: under-dispatch "
              f"{under/len(d):.0%} -> {u/len(d):.0%}")

    print("\n  Raising --percentile lowers under-dispatch and raises cost:")
    for q in (50, 75, 90, 95):
        pol_q = {}
        for k, g in d.groupby(keys, dropna=False):
            if len(g) >= 5:
                pol_q[f"{k[0]}|{k[1]}|{k[2]}"] = int(np.ceil(g.units.quantile(q / 100)))
        fb_q = {t: int(np.ceil(g.units.quantile(q / 100))) for t, g in d.groupby("type")}
        pq = d.apply(lambda r: pol_q.get(f"{r.type}|{r.severity}|{r.band}",
                                         fb_q.get(r.type, 1)), axis=1)
        print(f"    p{q:<3} -> under-dispatch {(pq < d.units).mean():>5.1%} · "
              f"surplus vehicles {float((pq - d.units).clip(lower=0).sum()):>7,.0f}")

    out = {"source": p.name, "n_rows_used": int(len(d)),
           "percentile": args.percentile,
           # WHAT kind of vehicle these counts describe. A police MPV log teaches you
           # how many POLICE cars go to a quarrel; it says nothing about ambulances.
           # Reading one as the other is the kind of silent provenance error that a
           # dispatch system must make structurally impossible.
           "unit_kind": args.unit_kind,
           "has_severity": bool(args.severity_col),
           "has_victims": bool(args.victims_col),
           "policy": policy, "fallback_by_type": fallback,
           "under_dispatch_rate": round(u / len(d), 4),
           "naive_rule_under_dispatch_rate": (round(under / len(d), 4)
                                              if under is not None else None),
           "max_units_ever_sent": int(d.units.max()),
           "cells": detail}
    f = OUT / "dispatch_policy.json"
    f.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"\n  wrote {f}")
    print("  Counts and the policy table only — no rows of your data. Safe to share.")
    print("  Copy it to call-agent/frontend/dispatch_policy.json to put it in the app.")


if __name__ == "__main__":
    main()
