"""Deep pass 4: everything Agent 2 could condition on, from the 2018 severity split.

Agent 2 today answers with one number per incident type. This asks what ELSE the real
log can teach it:

  1. the full DISTRIBUTION of units per incident at each severity (not just the mean —
     a policy picks a percentile, so the tail is the part that matters)
  2. whether dispatchers PRIORITISED severe calls (response time by severity)
  3. what the vehicle call-signs actually are — one fleet, or several kinds
  4. whether time of day changes the answer
"""
import re
import warnings
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[3]   # repo root, not a hardcoded drive

warnings.filterwarnings("ignore")
D = Path(f"{ROOT}/training-kit/C.Files.deidentified")
KEY, VEH = "CR.D.D.No.", "Call Passed to MPV No.\n(Call-Sign)"
DIFF = "MPV Differen-ce\n(Min.)\n(C-B)"
RECV = "Call Received at PA-100\n(A)"
DISP = "Time of Call Dispatched to MPV\n(B)"

SEV = {"accident2018": "ACCIDENT (no injury)",
       "injury2018": "ACCIDENT WITH INJURY",
       "fatal2018": "ACCIDENT FATAL"}


def hr(t):
    print("\n" + "=" * 92)
    print(t)
    print("=" * 92)


frames = {k: pd.read_csv(D / f"2018__{k}.csv", low_memory=False) for k in SEV}

hr("1. FULL DISTRIBUTION of units per incident, by severity")
print(f"{'severity':24} " + " ".join(f"{n:>7}" for n in range(1, 7)) + f" {'>=7':>7}  {'p75':>5} {'p90':>5} {'p95':>5}")
policy_rows = {}
for k, label in SEV.items():
    d = frames[k]
    d = d[d[KEY].notna()]
    per = d.groupby(KEY).size()
    tot = len(per)
    cells = []
    for n in range(1, 7):
        cells.append(f"{(per == n).sum()/tot:>6.1%}")
    cells.append(f"{(per >= 7).sum()/tot:>6.1%}")
    p75, p90, p95 = per.quantile(.75), per.quantile(.90), per.quantile(.95)
    policy_rows[label] = (per.mean(), p75, p90, p95, tot)
    print(f"{label:24} " + " ".join(cells) + f"  {p75:>5.1f} {p90:>5.1f} {p95:>5.1f}")

hr("2. Did dispatchers PRIORITISE severe calls? (dispatch delay, minutes)")
print(f"{'severity':24} {'n':>8} {'median':>8} {'mean':>8} {'p90':>8}")
for k, label in SEV.items():
    d = frames[k]
    a = pd.to_datetime(d[RECV], errors="coerce")
    b = pd.to_datetime(d[DISP], errors="coerce")
    delay = (b - a).dt.total_seconds() / 60
    delay = delay[(delay >= 0) & (delay < 120)]
    if len(delay):
        print(f"{label:24} {len(delay):>8,} {delay.median():>8.2f} "
              f"{delay.mean():>8.2f} {delay.quantile(.9):>8.2f}")

hr("3. Travel time to scene, by severity (MPV reach minus dispatch)")
print(f"{'severity':24} {'n':>8} {'median':>8} {'mean':>8}")
for k, label in SEV.items():
    d = frames[k]
    if DIFF in d.columns:
        v = pd.to_numeric(d[DIFF], errors="coerce")
        v = v[(v >= 0) & (v < 180)]
        if len(v):
            print(f"{label:24} {len(v):>8,} {v.median():>8.2f} {v.mean():>8.2f}")

hr("4. What ARE these vehicles? call-sign prefixes")
allv = pd.concat([frames[k][VEH] for k in SEV]).dropna().astype(str)
pref = allv.str.extract(r"^([A-Za-z]+)")[0].str.upper()
vc = pref.value_counts()
print(f"  {len(vc)} distinct prefixes, {allv.nunique():,} distinct call-signs")
print(vc.head(25).to_string())

hr("5. Does time of day change how many units are sent?")
for k, label in SEV.items():
    d = frames[k]
    d = d[d[KEY].notna()].copy()
    d["hr"] = pd.to_datetime(d[RECV], errors="coerce").dt.hour
    per = d.groupby([KEY]).agg(n=(VEH, "size"), hr=("hr", "first")).dropna()
    if len(per):
        night = per[(per.hr >= 22) | (per.hr < 6)]["n"]
        day = per[(per.hr >= 6) & (per.hr < 22)]["n"]
        print(f"  {label:24} day {day.mean():.2f} (n={len(day):,})   "
              f"night {night.mean():.2f} (n={len(night):,})")

hr("PROPOSED severity-aware policy (p75, the same rule your table already uses)")
print(f"{'severity':24} {'current policy':>15} {'p75 from data':>15} {'n incidents':>13}")
for label, (mean, p75, p90, p95, tot) in policy_rows.items():
    print(f"{label:24} {'1 (flat)':>15} {int(p75):>15} {tot:>13,}")
