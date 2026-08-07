"""Deep pass 2: a row is a VEHICLE, not a call. So how many vehicles per incident?

deep1 showed 138,597 rows but only 114,033 distinct case numbers, and the repeats are
the SAME incident with DIFFERENT vehicles (one STABBING drew TGR-48, PWR-58 and TGR-43).

That means the number of units sent to an incident is recoverable by counting rows per
case number — which is exactly what a dispatch policy needs, and it is the thing a
column-level survey cannot see. This checks whether the shipped policy actually used it.
"""
import json
import warnings
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[3]   # repo root, not a hardcoded drive

warnings.filterwarnings("ignore")
D = Path(f"{ROOT}/training-kit/C.Files.deidentified")


def hr(t):
    print("\n" + "=" * 92)
    print(t)
    print("=" * 92)


j = pd.read_csv(D / "jan2019__Sheet1.csv", low_memory=False)
j = j[j["CR.D.D.No."].notna()]

hr("How many vehicles were sent per incident?")
per = j.groupby("CR.D.D.No.").size()
print(f"incidents            : {len(per):,}")
print(f"total vehicle rows   : {per.sum():,}")
print(f"mean vehicles        : {per.mean():.2f}")
print("\ndistribution of vehicles per incident:")
print(per.value_counts().sort_index().to_string())
print(f"\nincidents with >1 vehicle: {(per > 1).sum():,}  ({(per > 1).mean():.1%})")

hr("Vehicles per incident, BY incident type")
nat = j.groupby("CR.D.D.No.")["Nature of Call"].first()
tab = pd.DataFrame({"vehicles": per, "nature": nat})
g = tab.groupby("nature")["vehicles"].agg(["count", "mean", "median", "max"])
g = g[g["count"] >= 50].sort_values("mean", ascending=False)
print(g.head(30).to_string())

hr("Does the shipped dispatch_policy.json match this data?")
pol = json.load(open(f"{ROOT}/call-agent/frontend/dispatch_policy.json"))
print(f"policy says it used   : {pol['n_rows_used']:,} rows from {pol['source']}")
print(f"this file has         : {len(j):,} rows / {len(per):,} incidents")
print(f"policy percentile     : p{pol['percentile']}  unit_kind={pol['unit_kind']}")
print(f"policy has_severity   : {pol['has_severity']}   has_victims: {pol['has_victims']}")
print("\npolicy's learned counts vs what this data actually shows:")
print(f"{'type':10} {'policy says':>12} {'actual mean':>12} {'actual p75':>11} {'n incidents':>12}")

# how the 91 raw categories map onto the project's four types
MAP = {
    "accident": ["ACCIDENT", "ACCIDENT WITH INJURY", "ACCIDENT FATAL", "ROAD RAGE"],
    "fire": ["FIRE MAJOR", "FIRE MINOR", "FIRE CRACKERS", "BUILDING COLLAPSE"],
    "medical": ["MEDICAL EMERGENCY", "UNCONSCIOUS", "BURN INJURED", "HURT",
                "ATT. TO SUCIDE  M", "ATT. TO SUCIDE  F", "ATT. TO SUICIDE"],
    "crime": ["QUARREL", "THEFT", "SNATCHING", "ROBBERY", "BURGLARY", "STABBING",
              "MURDER", "FIRING", "RAPE", "KIDNAPPING", "DACOITY", "SHOOTOUT",
              "MOLESTATION", "ATT. TO MURDER", "M.V.THEFT", "PICK POCKETING"],
}
for t, cats in MAP.items():
    sub = tab[tab["nature"].isin(cats)]["vehicles"]
    if len(sub):
        print(f"{t:10} {pol['fallback_by_type'].get(t, '-'):>12} "
              f"{sub.mean():>12.2f} {sub.quantile(0.75):>11.1f} {len(sub):>12,}")

hr("What does this log actually cover? (police vs medical)")
counts = j["Nature of Call"].value_counts()
tot = counts.sum()
for t, cats in MAP.items():
    n = counts[counts.index.isin(cats)].sum()
    print(f"  {t:10} {n:>7,} rows  ({n/tot:5.1%})")
other = tot - sum(counts[counts.index.isin(c)].sum() for c in MAP.values())
print(f"  {'unmapped':10} {other:>7,} rows  ({other/tot:5.1%})")
