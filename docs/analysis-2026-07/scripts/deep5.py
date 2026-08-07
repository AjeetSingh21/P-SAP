"""Deep pass 5: the 52 MB call_flow file I dismissed, and Police Data_Delhi properly.

I called call_flow_report_feb2019 "page dumps" because every sheet had repeating
headers and Unnamed columns — that is what a PDF-to-Excel conversion looks like. But a
de-identified '__extracted' copy exists, which means somebody already un-dumped it.
This finds out what is actually in there.

Police Data_Delhi is the other one I only skimmed: 5 linked sheets, and the notebooks
now tell me Sample.xlsx is its TEMPLATE — so this is the human-filled version of what
Gemini was asked to reproduce. That makes it the closest thing to ground truth in the
repo, and it deserves a row-level look.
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


# ---------------------------------------------------------------- call flow
hr("call_flow_feb2019__extracted.csv — what did the 52 MB file become?")
cf = pd.read_csv(D / "call_flow_feb2019__extracted.csv", low_memory=False)
print(f"rows {len(cf):,}   cols {len(cf.columns)}")
print(f"columns: {[str(c)[:34] for c in cf.columns]}")
print("\nfill rate and cardinality per column:")
for c in cf.columns:
    s = cf[c]
    print(f"  {str(c)[:38]:38} fill={s.notna().mean():5.1%}  uniq={s.nunique():>8,}")

print("\n-- 4 real rows --")
print(cf.head(4).to_string(max_colwidth=26))

key = next((c for c in cf.columns if "CR.D.D" in str(c) or "D.D" in str(c)), None)
veh = next((c for c in cf.columns if "Call-Sign" in str(c) or "MPV" in str(c)), None)
nat = next((c for c in cf.columns if "Nature" in str(c)), None)
print(f"\nidentified -> key={key!r}  vehicle={veh!r}  nature={nat!r}")

if key and veh:
    d = cf[cf[key].notna()]
    per = d.groupby(key).size()
    print(f"\nincidents {len(per):,} | vehicle rows {int(per.sum()):,} | "
          f"mean {per.mean():.2f} | p75 {per.quantile(.75):.1f} | max {int(per.max())}")

if nat:
    print(f"\nnature of call — {cf[nat].nunique()} distinct, top 15:")
    print(cf[nat].value_counts().head(15).to_string())

# is this the same incidents as jan2019 / 2018, or new data?
hr("Is the Feb-2019 call flow NEW incidents, or a copy of what I already have?")
try:
    j = pd.read_csv(D / "jan2019__Sheet1.csv", low_memory=False, usecols=["CR.D.D.No."])
    a = set(cf[key].dropna().astype(str)) if key else set()
    b = set(j["CR.D.D.No."].dropna().astype(str))
    print(f"  call_flow incidents : {len(a):,}")
    print(f"  jan2019 incidents   : {len(b):,}")
    print(f"  overlap             : {len(a & b):,}")
except Exception as e:
    print(f"  could not compare: {e}")

# ---------------------------------------------------------------- police data
hr("Police Data_Delhi.xlsx — the human-filled version of Sample.xlsx's template")
P = f"{ROOT}/text-analyzer/Data/Police Data_Delhi.xlsx"
sheets = pd.read_excel(P, sheet_name=None)
print(f"sheets: {list(sheets)}")
for name, df in sheets.items():
    key2 = "Crash_id" if "Crash_id" in df.columns else df.columns[0]
    ic = "Internal coding" if "Internal coding" in df.columns else None
    n_units = df.groupby([key2, ic]).ngroups if ic else df[key2].nunique()
    print(f"\n-- {name}: rows={len(df):,}  distinct {key2}={df[key2].nunique():,}  "
          f"distinct crashes={n_units:,}")

acc = sheets["accidentdetails"]
print("\n-- accidentdetails: is a row a crash, or a person? --")
print(f"  rows {len(acc):,}  unique (Crash_id, Internal coding) {acc.groupby(['Crash_id','Internal coding']).ngroups:,}")
print(f"  unique Descriptions {acc['Description'].nunique():,}")
print(f"  fully duplicated rows {acc.duplicated().sum():,}")
print("\n  years:")
print(acc["Year"].value_counts().to_string())
print("\n  casualty totals across the whole file:")
for c in ["No.of persons Killed", "No.of persons greviously injured",
          "No. of persons with minor injury", "No. of persons with no injury"]:
    if c in acc.columns:
        v = pd.to_numeric(acc[c], errors="coerce")
        print(f"    {c[:44]:44} sum={int(v.sum()):>6,}  mean={v.mean():.2f}")
