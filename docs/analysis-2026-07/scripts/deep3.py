"""Deep pass 3: the 2018 files — and the thing Agent 2 is missing.

The 2018 log ships SPLIT BY SEVERITY: accident2018 / injury2018 / fatal2018, plus
all2018. That split is exactly the dimension `dispatch_policy.json` says it does not
have (`has_severity: false`), which is why its whole table collapses to four numbers.

If these three files describe the same incidents at three severities, then vehicles-per-
incident can be computed PER SEVERITY, and Agent 2 stops treating a fatal crash and a
fender-bender identically.

De-identified copies only. Nothing identifying is printed.
"""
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


FILES = {
    "all2018":      "2018__all2018.csv",
    "accident2018": "2018__accident2018.csv",
    "injury2018":   "2018__injury2018.csv",
    "fatal2018":    "2018__fatal2018.csv",
}

frames = {}
hr("What is in each 2018 file?")
for name, fn in FILES.items():
    df = pd.read_csv(D / fn, low_memory=False)
    frames[name] = df
    print(f"\n-- {name}  rows={len(df):,}  cols={len(df.columns)}")
    print(f"   columns: {[str(c)[:28] for c in df.columns][:12]}")

# which column identifies an incident, and which the vehicle?
hr("Finding the incident key and the vehicle column")
df = frames["all2018"]
for c in df.columns:
    s = str(c)
    if any(k in s.lower() for k in ["cr.d.d", "no.", "nature", "call-sign", "mpv"]):
        print(f"  {s[:44]:44} unique={df[c].nunique():>8,}  fill={df[c].notna().mean():.0%}")

KEY = next((c for c in df.columns if "CR.D.D" in str(c)), None)
VEH = next((c for c in df.columns if "Call-Sign" in str(c) or "MPV No" in str(c)), None)
NAT = next((c for c in df.columns if "Nature" in str(c)), None)
print(f"\n  incident key -> {str(KEY)[:40]!r}")
print(f"  vehicle col  -> {str(VEH)[:40]!r}")
print(f"  nature col   -> {str(NAT)[:40]!r}")

hr("VEHICLES PER INCIDENT, BY SEVERITY  <- what Agent 2 needs")
print(f"{'file':14} {'incidents':>10} {'vehicle rows':>13} {'mean':>7} {'median':>7} {'p75':>6} {'max':>5}")
for name in ("accident2018", "injury2018", "fatal2018"):
    d = frames[name]
    k = next((c for c in d.columns if "CR.D.D" in str(c)), None)
    if k is None:
        print(f"{name:14}  no incident key column")
        continue
    d = d[d[k].notna()]
    per = d.groupby(k).size()
    print(f"{name:14} {len(per):>10,} {int(per.sum()):>13,} {per.mean():>7.2f} "
          f"{per.median():>7.1f} {per.quantile(.75):>6.1f} {int(per.max()):>5}")

hr("Do the severity files overlap, or are they disjoint?")
sets = {}
for name in ("accident2018", "injury2018", "fatal2018"):
    d = frames[name]
    k = next((c for c in d.columns if "CR.D.D" in str(c)), None)
    if k is not None:
        sets[name] = set(d[k].dropna())
        print(f"  {name:14} {len(sets[name]):>8,} incidents")
ks = list(sets)
for i in range(len(ks)):
    for j in range(i + 1, len(ks)):
        ov = len(sets[ks[i]] & sets[ks[j]])
        print(f"  overlap {ks[i]} & {ks[j]}: {ov:,}")

hr("What incident categories appear in each severity file?")
for name in ("accident2018", "injury2018", "fatal2018"):
    d = frames[name]
    n = next((c for c in d.columns if "Nature" in str(c)), None)
    if n is not None:
        vc = d[n].value_counts().head(6)
        print(f"\n  {name}:")
        for k, v in vc.items():
            print(f"     {str(k)[:44]:44} {v:>7,}")
