"""Deep pass 1: the Delhi police CALL LOGS. What is each file actually a record of?

Uses the DE-IDENTIFIED copies (C.Files.deidentified) — caller name, phone and home
address are already stripped there, and nothing in this script prints a full row.

Questions this answers, which a column survey cannot:
  * What does ONE ROW represent — a call? a dispatch? a vehicle movement?
  * What time period does it cover, really (not what the filename claims)?
  * Are these files different data, or the same data twice?
  * What are all 91 'Nature of Call' values, and are they clean or dirty?
  * How many rows are actually usable vs padding/repeated headers?
"""
import warnings
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[3]   # repo root, not a hardcoded drive

warnings.filterwarnings("ignore")
D = Path(f"{ROOT}/training-kit/C.Files.deidentified")
pd.set_option("display.max_rows", 200)


def hr(t):
    print("\n" + "=" * 92)
    print(t)
    print("=" * 92)


def timespan(s: pd.Series, label: str):
    """Parse a column as datetime and report the real span."""
    dt = pd.to_datetime(s, errors="coerce", dayfirst=True)
    ok = dt.notna().sum()
    if ok:
        print(f"  {label:34} parsed {ok:,}/{len(s):,}  "
              f"from {dt.min()}  to {dt.max()}")
    else:
        print(f"  {label:34} could not parse as a date")
    return dt


# ---------------------------------------------------------------- jan2019
hr("jan2019__Sheet1.csv  — what IS a row here?")
j = pd.read_csv(D / "jan2019__Sheet1.csv", low_memory=False)
print(f"total rows: {len(j):,}   columns: {len(j.columns)}")

print("\n-- 5 real rows, the columns that carry meaning --")
cols = ["CR.D.D.No.", "Nature of Call", "Call Received at PA-100\n(A)",
        "Call Passed to MPV No.\n(Call-Sign)", "Time of Call Dispatched to MPV\n(B)",
        "Police\nStation"]
cols = [c for c in cols if c in j.columns]
print(j[cols].head(5).to_string())

print("\n-- is one row one call? --")
print(f"  rows                     : {len(j):,}")
print(f"  unique CR.D.D.No.        : {j['CR.D.D.No.'].nunique():,}")
dup = j['CR.D.D.No.'].duplicated().sum()
print(f"  duplicated CR.D.D.No.    : {dup:,}")
if dup:
    ex = j[j['CR.D.D.No.'].duplicated(keep=False)].sort_values('CR.D.D.No.')
    print("\n  a repeated case number, all its rows:")
    print(ex[cols].head(6).to_string())

print("\n-- real time span --")
timespan(j["Call Received at PA-100\n(A)"], "call received")
timespan(j["Time of Call Dispatched to MPV\n(B)"], "dispatched to vehicle")

print("\n-- ALL 'Nature of Call' values, with counts --")
vc = j["Nature of Call"].value_counts()
print(f"  {len(vc)} distinct values")
print(vc.to_string())

# ---------------------------------------------------------------- is Sheet4 a copy?
hr("jan2019__Sheet4.csv — different data, or the same sheet twice?")
j4 = pd.read_csv(D / "jan2019__Sheet4.csv", low_memory=False)
print(f"Sheet1 rows {len(j):,} | Sheet4 rows {len(j4):,}")
print(f"same columns? {list(j.columns) == list(j4.columns)}")
common = set(j["CR.D.D.No."].dropna()) & set(j4["CR.D.D.No."].dropna())
print(f"case numbers in Sheet1: {j['CR.D.D.No.'].nunique():,}")
print(f"case numbers in Sheet4: {j4['CR.D.D.No.'].nunique():,}")
print(f"overlap                : {len(common):,}")
if len(j) == len(j4) and list(j.columns) == list(j4.columns):
    same = j.equals(j4)
    print(f"byte-identical frames? {same}")
