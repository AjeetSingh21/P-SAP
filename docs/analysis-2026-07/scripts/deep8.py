"""Deep pass 8: FINAL SWEEP. Every remaining file, judged for Agent 2 usefulness."""
import json
import re
import warnings
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[3]   # repo root, not a hardcoded drive

warnings.filterwarnings("ignore")


def hr(t):
    print("\n" + "=" * 92)
    print(t)
    print("=" * 92)


# ---------------------------------------------------------------- 1
hr("1. Police Data_Delhi — the 3 sheets I never opened")
P = f"{ROOT}/text-analyzer/Data/Police Data_Delhi.xlsx"
sh = pd.read_excel(P, sheet_name=None)
veh = sh["vehicledetails"]
print(f"vehicledetails: {len(veh):,} rows over "
      f"{veh.groupby(['Crash_id','Internal coding']).ngroups:,} crashes")
print("\nvehicles per crash:")
vpc = veh.groupby(["Crash_id", "Internal coding"]).size()
print(vpc.value_counts().sort_index().to_string())
print(f"\nmean vehicles per crash: {vpc.mean():.2f}")
print("\nvehicle types involved:")
print(veh["Vehicle Type"].value_counts().head(12).to_string())

oth = sh["otherpersoninvolved"]
print(f"\notherpersoninvolved: {len(oth):,} rows")
print("injury outcome of non-drivers:")
print(oth["Injury type"].value_counts().to_string())

drv = sh["driverdetails"]
print(f"\ndriverdetails: {len(drv):,} rows")
print("injury outcome of drivers:")
print(drv["Injury type"].value_counts().to_string())

# ---------------------------------------------------------------- 2
hr("2. call_log_2019_challan — 15,601 rows")
c = pd.read_csv(f"{ROOT}/training-kit/C.Files.deidentified/call_log_2019_challan__Sheet1.csv",
                low_memory=False)
print(f"rows {len(c):,}  cols {list(c.columns)}")
print(f"\ncomplaint:\n{c['complaint'].value_counts().to_string()}")
print(f"\nunique challan_no: {c['challan_no'].nunique():,}  (rows {len(c):,})")
print(f"districts: {c['District_Name'].nunique()}   police stations: {c['ps_name'].nunique()}")
print("\nis there any vehicle/unit column? ->",
      [x for x in c.columns if any(k in x.lower() for k in ["mpv", "veh", "unit", "sign"])] or "NONE")

# ---------------------------------------------------------------- 3
hr("3. The Delhi_Accident derived files — new data or slices?")
for f in ["Delhi_Accident_2018_data_cleaned.xlsx", "Delhi_Accident_Filtered.xlsx",
          "Delhi_Accident_Grouped.xlsx"]:
    d = pd.read_excel(f"{ROOT}/text-analyzer/Data/{f}")
    print(f"\n-- {f}: rows={len(d):,} cols={list(d.columns)}")
    if "Nature of call" in d.columns:
        print(d["Nature of call"].value_counts().to_string())
    if "MPV assigned" in d.columns:
        print(f"   MPV assigned: {d['MPV assigned'].nunique()} distinct")
    if "vehicle_count" in d.columns:
        print(f"   vehicle_count: {d['vehicle_count'].value_counts().to_dict()}")

# ---------------------------------------------------------------- 4
hr("4. overrides.jsonl — real operator decisions?")
p = Path(f"{ROOT}/call-agent/frontend/overrides/overrides.jsonl")
if p.exists():
    rows = [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
    print(f"rows: {len(rows)}")
    if rows:
        print(f"keys: {list(rows[0])}")
        df = pd.json_normalize(rows)
        for c in df.columns:
            if df[c].nunique() < 12:
                print(f"  {c[:40]:40} {df[c].value_counts().head(5).to_dict()}")
else:
    print("not found")

# ---------------------------------------------------------------- 5
hr("5. Small files: PSLL, police_stations_incidents, Models Predictions, emergency_logs")
for path in [f"{ROOT}/text-analyzer/Data/PSLL.xlsx",
             f"{ROOT}/text-analyzer/Data/police_stations_incidents.csv",
             f"{ROOT}/resource-allocation/Models Predictions.csv",
             f"{ROOT}/resource-allocation/emergency_logs.xlsx"]:
    try:
        d = pd.read_excel(path) if path.endswith(("xlsx", "xls")) else pd.read_csv(path)
        print(f"\n-- {Path(path).name}: rows={len(d):,} cols={list(d.columns)[:9]}")
        print(d.head(2).to_string(max_colwidth=24))
    except Exception as e:
        print(f"\n-- {Path(path).name}: FAILED {e}")

# ---------------------------------------------------------------- 6
hr("6. datasets/Firs + 2013 FIR folder — other states")
for d in [Path(f"{ROOT}/datasets/Firs"),
          Path(f"{ROOT}/datasets/FIR_delhi_north/FIR_delhi_north/2013 FIR")]:
    print(f"\n-- {d}")
    if d.exists():
        for f in sorted(d.rglob("*"))[:12]:
            if f.is_file():
                print(f"   {f.stat().st_size:>10,}  {f.relative_to(d)}")
    else:
        print("   missing")
