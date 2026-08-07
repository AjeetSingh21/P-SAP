"""A full profile of EVERY dataset in this project, and what each could actually be used for.

WHY
---
Datasets in this repo have been examined one at a time, when something prompted a look.
That is how call_flow_feb2019 - the largest dispatch log in the project, 204,549
incidents - sat unused while the policy trained on the smaller January file, and how the
FIR allocator label went 154 rows deep on the wrong column. A file-by-file profile,
written down once, is cheaper than rediscovering the same thing repeatedly.

WHAT IT DOES
------------
For every tabular file:
  * finds the REAL header row, because several of these are paginated report exports
    whose first rows are "DELHI POLICE CONTROL ROOM" and a page number, not columns
  * profiles every column: fill rate, distinct values, an example
  * tags each column against what this project needs, so the output answers
    "what is this good FOR" and not merely "what is in it"

CAPABILITY TAGS
---------------
  NARRATIVE  free text describing an incident   -> Agent 1 training / evaluation
  TYPE       incident category                  -> Agent 1 target, Agent 2 key
  SEVERITY   fatal / injury / grievous flags    -> Agent 2 key
  UNIT       a dispatched vehicle id or count   -> Agent 2 counts  (the scarce one)
  TIME       a timestamp or duration            -> baseline, response-time work
  GEO        coordinates                        -> Agent 3 coverage
  PLACE      station / district / address       -> Agent 3 zones
  CASUALTY   counts of people hurt or killed    -> Agent 2 casualty bands

    python docs/analysis-2026-07/scripts/dataset_audit.py > audit.txt
"""
import re
import warnings
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[3]   # repo root, not a hardcoded drive

warnings.filterwarnings("ignore")

ROOTS = [rf"{ROOT}\datasets", rf"{ROOT}\training-kit",
         rf"{ROOT}\resource-allocation", rf"{ROOT}\text-analyzer\Data",
         rf"{ROOT}\coverage-optimizer"]

SKIP_DIRS = ("node_modules", ".venv", "__pycache__", "build\\dispatch_jan_feb")

TAGS = {
    "NARRATIVE": ("description", "narrative", "comment", "detail", "transcript",
                  "conversation", "text", "remark", "facts"),
    "TYPE":      ("nature of call", "type", "category", "complaint", "crime head",
                  "offence", "class"),
    "SEVERITY":  ("severity", "fatal", "grievous", "injur", "hurt", "priority"),
    "UNIT":      ("mpv", "call-sign", "callsign", "unit", "vehicle_assigned",
                  "vehicles_assigned", "resource", "responder", "pcr", "beat"),
    "TIME":      ("time", "date", "differen", "duration", "hour", "timestamp"),
    "GEO":       ("lat", "lon", "lng", "coord", "geometry", "x_coord", "y_coord"),
    "PLACE":     ("station", "district", "addr", "location", "zone", "area", "ps_name",
                  "place", "beat_name"),
    "CASUALTY":  ("victim", "casualt", "death", "died", "killed", "n_person",
                  "persons", "count"),
}


def tags_for(col: str) -> list[str]:
    lc = re.sub(r"\s+", " ", str(col)).strip().lower()
    return [t for t, keys in TAGS.items() if any(k in lc for k in keys)]


def find_header(df0: pd.DataFrame, limit: int = 40) -> int:
    """Row index that looks most like a header: many short, distinct, non-numeric cells."""
    best, best_score = 0, -1
    for i in range(min(limit, len(df0))):
        vals = [str(v).strip() for v in df0.iloc[i].tolist()
                if pd.notna(v) and str(v).strip()]
        if len(vals) < 3:
            continue
        short = [v for v in vals if len(v) < 45]
        texty = [v for v in short if not re.fullmatch(r"[\d.,:/ -]+", v)]
        score = len(set(texty))
        if score > best_score:
            best, best_score = i, score
    return best


def profile(df: pd.DataFrame, label: str) -> None:
    df = df.dropna(axis=1, how="all")
    if df.empty:
        print(f"   (empty)")
        return
    print(f"   {df.shape[0]:,} rows x {df.shape[1]} cols")
    for c in df.columns:
        s = df[c]
        fill = s.notna().mean()
        if fill < 0.005:
            continue
        ex = str(s.dropna().iloc[0]) if s.notna().any() else ""
        ex = re.sub(r"\s+", " ", ex)[:46]
        tg = ",".join(tags_for(c))
        name = re.sub(r"\s+", " ", str(c))[:34]
        print(f"      {name:<36} {fill:6.1%} uniq={s.nunique():<7} "
              f"{'['+tg+']' if tg else '':<22} e.g. {ex}")


def main() -> None:
    seen, files = set(), []
    for r in ROOTS:
        p = Path(r)
        if not p.exists():
            continue
        for f in sorted(p.rglob("*")):
            if not f.is_file() or f.suffix.lower() not in {".csv", ".xlsx", ".xls"}:
                continue
            if any(s in str(f) for s in SKIP_DIRS) or f.stat().st_size < 5_000:
                continue
            if f.name in seen:                    # same file copied across folders
                continue
            seen.add(f.name)
            files.append(f)

    print("=" * 96)
    print(f"DATASET AUDIT - {len(files)} distinct files")
    print("=" * 96)

    for f in files:
        size = f.stat().st_size / 1024**2
        print(f"\n{'-'*96}\n{f.relative_to(ROOT)}   ({size:.1f} MB)\n{'-'*96}")
        try:
            if f.suffix.lower() == ".csv":
                profile(pd.read_csv(f, low_memory=False), f.name)
            else:
                xl = pd.ExcelFile(f)
                for sheet in xl.sheet_names:
                    raw = pd.read_excel(f, sheet_name=sheet, header=None, nrows=45)
                    if raw.empty:
                        continue
                    h = find_header(raw)
                    df = pd.read_excel(f, sheet_name=sheet, header=h)
                    print(f"  [sheet {sheet}]  header row {h}")
                    profile(df, sheet)
        except Exception as exc:                              # noqa: BLE001
            print(f"   ! unreadable: {type(exc).__name__}: {exc}")


if __name__ == "__main__":
    main()
