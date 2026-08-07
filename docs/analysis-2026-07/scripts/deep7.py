"""Deep pass 7: the three gaps that could change the Agent 2 plan.

  A. Delhi_Accident_2018_data.xlsx  — 99,489 crash records, never opened properly
  B. coverage-optimizer/build/*     — what Agent 3 actually runs on, never opened
  C. call_flow_feb2019 response times — 95.8% filled, found but not analysed

Everything here is judged by one question: does it help Agent 2 decide WHAT to send
and HOW MANY?
"""
import warnings
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[3]   # repo root, not a hardcoded drive

warnings.filterwarnings("ignore")


def hr(t):
    print("\n" + "=" * 92)
    print(t)
    print("=" * 92)


# ================================================================ A
hr("A. Delhi_Accident_2018_data.xlsx — 99,489 crash records")
a = pd.read_excel(f"{ROOT}/text-analyzer/Data/Delhi_Accident_2018_data.xlsx")
print(f"rows {len(a):,}  cols {len(a.columns)}")
KEY = "CR.D.D.No."
VEH = next((c for c in a.columns if "Call-Sign" in str(c)), None)
NAT = next((c for c in a.columns if "Nature" in str(c)), None)
print(f"key={KEY!r} vehicle={VEH!r} nature={NAT!r}")
print(f"\nunique incidents: {a[KEY].nunique():,}")
per = a[a[KEY].notna()].groupby(KEY).size()
print(f"vehicles per incident: mean {per.mean():.2f}  p75 {per.quantile(.75):.1f}  max {int(per.max())}")
print(f"\nnature of call:\n{a[NAT].value_counts().to_string()}")

print("\n-- vehicles per incident BY severity (this file's 3 categories) --")
nat_first = a[a[KEY].notna()].groupby(KEY)[NAT].first()
tab = pd.DataFrame({"n": per, "nat": nat_first})
print(tab.groupby("nat")["n"].agg(["count", "mean", "median",
                                   lambda s: s.quantile(.75), "max"])
      .rename(columns={"<lambda_0>": "p75"}).to_string())

print("\n-- does it overlap the 2018 severity files? --")
try:
    inj = pd.read_csv(f"{ROOT}/training-kit/C.Files.deidentified/2018__injury2018.csv",
                      low_memory=False, usecols=[KEY])
    ov = len(set(a[KEY].dropna().astype(str)) & set(inj[KEY].dropna().astype(str)))
    print(f"   overlap with injury2018: {ov:,}")
except Exception as e:
    print(f"   compare failed: {e}")

print("\n-- response-time columns, fill rates --")
for c in a.columns:
    if any(k in str(c) for k in ["Reach", "Differen", "Time"]):
        s = pd.to_numeric(a[c], errors="coerce")
        print(f"   {str(c)[:40]:40} fill={a[c].notna().mean():5.1%}  "
              f"median={s.median() if s.notna().any() else float('nan')}")

# ================================================================ B
hr("B. coverage-optimizer/build — what Agent 3 runs on")
B = Path(f"{ROOT}/coverage-optimizer/build")
for f in sorted(B.glob("*.csv")):
    d = pd.read_csv(f)
    print(f"\n-- {f.name}  rows={len(d):,}  cols={list(d.columns)[:9]}")
    print(d.head(3).to_string(max_colwidth=22))

# ================================================================ C
hr("C. call_flow_feb2019 — the 95.8%-filled response times")
cf = pd.read_csv(f"{ROOT}/training-kit/C.Files.deidentified/call_flow_feb2019__extracted.csv",
                 low_memory=False)
lp = pd.to_numeric(cf["LP Difference (Min.) (E-D)"], errors="coerce")
lp = lp[(lp >= 0) & (lp <= 240)]
print(f"usable response times: {len(lp):,}")
print(f"  median {lp.median():.1f} min | mean {lp.mean():.1f} | p90 {lp.quantile(.9):.1f} | p95 {lp.quantile(.95):.1f}")
print(f"  within 10 min: {(lp <= 10).mean():.1%}   within 30 min: {(lp <= 30).mean():.1%}")

print("\n-- response time BY incident type --")
cf["_lp"] = pd.to_numeric(cf["LP Difference (Min.) (E-D)"], errors="coerce")
g = cf[(cf._lp >= 0) & (cf._lp <= 240)].groupby("Nature of Call")["_lp"]
res = g.agg(["count", "median", "mean"]).sort_values("count", ascending=False).head(15)
print(res.to_string())

print("\n-- police stations: how many, and how uneven? --")
ps = cf["Police Station"].value_counts()
print(f"  {len(ps)} stations | busiest {ps.iloc[0]:,} calls | quietest {ps.iloc[-1]:,}")
print(ps.head(10).to_string())
