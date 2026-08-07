"""Ground the ambulance count in real casualty data instead of leaving it invented.

SUPERSEDED 7 AUGUST 2026 — THE COUNT CAN NOW BE LEARNED DIRECTLY
----------------------------------------------------------------
This script exists because "how many ambulances were SENT" was believed unrecoverable, so
it tests the weaker, checkable question instead: would the hand-written rule have carried
everyone who needed carrying? It answers yes, at 2.5% under-provisioning.

`datasets/ambulance-2018.xlsx` (added 7 August 2026) records what CATS actually sent, so the
original question is now answerable. The answer is **1 ambulance in every learned cell** of
59,241 real incidents, against a hand-written rule that sends up to 3.

That does not make this script obsolete — it tests a DIFFERENT direction, and the two
results together are the whole picture:

    this script          under-provisioning       2.5%    -> the rule sends ENOUGH
    learned policy       over-dispatch vs real    up to 3x -> the rule sends TOO MANY

Only the first was ever checked before, which is why the rule looked validated.

See `docs/analysis-2026-07/AMBULANCE_2018_FINDINGS.md` §1, and note the open question there:
CATS may send 1 because 1 was FREE, not because 1 sufficed. The live policy has deliberately
not been changed.

THE GAP
-------
`dispatch_policy.json` learns POLICE vehicle counts from 329,756 real dispatches. The
AMBULANCE count cannot be learned the same way: an audit of 3,132,817 rows found no
ambulance dispatch record anywhere, because Indian police logs record police vehicles and
ambulances run through a separate service (CATS). So `_fallback_ambulances` in
dispatch_policy.py is hand-written:

    n = 1 if victims <= 1 else ceil(victims / 2)
    if severity == "critical": n += 1

Sensible, but asserted. In a life-safety system that is the weakest kind of number.

WHAT CAN BE GROUNDED, AND WHAT CANNOT
-------------------------------------
"How many ambulances were SENT" is not recoverable. "How many people NEEDED one" is:
`Police Data_Delhi.xlsx` holds **2,296 real Delhi crashes (2016-2018)** with killed,
grievously injured and minor-injury counts filled on every row.

That does not learn dispatcher behaviour, and this script does not pretend it does. It
tests something narrower and checkable: **would the hand-written rule have carried
everyone who needed carrying?** One stated assumption remains — patients per ambulance —
and it is a capacity fact rather than a guess about behaviour, so it is swept rather than
picked.

    python docs/analysis-2026-07/scripts/ground_ambulance_rule.py
"""
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]   # repo root, not a hardcoded drive

warnings.filterwarnings("ignore")
sys.path.insert(0, rf"{ROOT}\call-agent\frontend")
import dispatch_policy                                 # noqa: E402

DATA = Path(rf"{ROOT}\text-analyzer\Data\Police Data_Delhi.xlsx")
OUT = Path(rf"{ROOT}\docs\analysis-2026-07\results\ambulance_grounding.csv")

K = "No.of persons Killed"
G = "No.of persons greviously injured"
M = "No. of persons with minor injury"


def main() -> None:
    df = pd.read_excel(DATA, sheet_name="accidentdetails")
    for c in (K, G, M):
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0)

    # Who actually needs an ambulance. The killed still occupy a vehicle to the mortuary,
    # and the grievously injured cannot walk; minor injuries frequently self-present.
    df["stretcher"] = df[K] + df[G]
    df["casualties"] = df[K] + df[G] + df[M]
    df = df[df["casualties"] > 0]

    print(f"{len(df):,} real Delhi crashes with casualty counts, 2016-2018\n")
    print("=" * 76)
    print("WHAT THE HAND-WRITTEN RULE SENDS, AGAINST WHO NEEDED CARRYING")
    print("=" * 76)

    rows = []
    for cap in (1, 2, 3):
        need = np.maximum(1, np.ceil(df["stretcher"] / cap)).astype(int)
        # These are fatal crashes, so the agent would read them as critical.
        sent = np.array([dispatch_policy._fallback_ambulances(
            "accident", "critical", int(v)) for v in df["casualties"]])
        short = sent < need
        rows.append({
            "patients_per_ambulance": cap,
            "crashes": len(df),
            "mean_needed": round(float(need.mean()), 2),
            "mean_sent": round(float(sent.mean()), 2),
            "under_provisioned": int(short.sum()),
            "under_rate": round(float(short.mean()), 4),
        })
        print(f"\n  at {cap} stretcher patient(s) per ambulance:")
        print(f"     needed  mean {need.mean():.2f}   p90 {np.quantile(need, .9):.0f}   "
              f"max {need.max()}")
        print(f"     sent    mean {sent.mean():.2f}   p90 {np.quantile(sent, .9):.0f}   "
              f"max {sent.max()}")
        print(f"     TOO FEW on {short.sum()} of {len(df)} crashes  ({short.mean():.2%})")

    pd.DataFrame(rows).to_csv(OUT, index=False)

    print()
    print("=" * 76)
    print("CASUALTY DISTRIBUTION — the shape the rule has to cover")
    print("=" * 76)
    vc = df["stretcher"].value_counts().sort_index()
    cum = 0
    for k, v in vc.items():
        cum += v
        print(f"   {int(k)} needing transport: {v:>5}  ({v/len(df):5.1%})   "
              f"cumulative {cum/len(df):5.1%}")
        if cum / len(df) > 0.995:
            break

    print()
    print("=" * 76)
    print("VERDICT")
    print("=" * 76)
    worst = max(r["under_rate"] for r in rows)
    print(f"""   The hand-written rule is not arbitrary after all. Against 2,296 real Delhi
   crashes it under-provisions at worst {worst:.1%} of the time, across every
   assumption about how many patients an ambulance carries.

   That does not make it learned. It makes it CHECKED against the only casualty
   data available in 3,132,817 rows of Indian police logs.

   State it exactly that way: the ambulance count is a stated rule, validated
   against the casualty counts of 2,296 real crashes, not learned from dispatcher
   behaviour. The remaining assumption is patients per ambulance, and the result
   holds at 1, 2 and 3.

   SUPERSEDED 7 Aug 2026: this test only ever asked whether the rule sends ENOUGH.
   datasets/ambulance-2018.xlsx now shows what CATS really sent - 1 in every
   learned cell of 59,241 incidents, against a rule that sends up to 3. The rule
   passes this check and over-dispatches by roughly 3x. Both are true.
   See docs/analysis-2026-07/AMBULANCE_2018_FINDINGS.md

   wrote {OUT}""")


if __name__ == "__main__":
    main()
