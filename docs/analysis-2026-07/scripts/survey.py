"""Profile every tabular file in PSAP: columns, fill rate, cardinality, samples.

Goal: find which columns could train a model for the call-agent's job
(transcript -> type / severity / location / services / victims / hazards / emotion).
"""
import json
import sys
import warnings
from pathlib import Path

import pandas as pd

warnings.filterwarnings("ignore")
pd.set_option("display.width", 200)

ROOT = Path(__file__).resolve().parents[3]
MAX_ROWS = 120_000          # cap so a 42 MB csv doesn't eat the 8 GB laptop

FILES = [
    "text-analyzer/Data/Delhi_Accident_2018_data.xlsx",
    "text-analyzer/Data/Delhi_Accident_2018_data_cleaned.xlsx",
    "text-analyzer/Data/Delhi_Accident_Filtered.xlsx",
    "text-analyzer/Data/Delhi_Accident_Grouped.xlsx",
    "text-analyzer/Data/Police Data_Delhi.xlsx",
    "text-analyzer/Data/sample1000.xlsx",
    "text-analyzer/Data/sample500.xlsx",
    "text-analyzer/Data/FIR_Dataset.xlsx",
    "text-analyzer/Data/PSLL.xlsx",
    "text-analyzer/Data/jan2019.xlsx",
    "datasets/accident_details_1.xlsx",
    "datasets/FIR_delhi_north/Sample.xlsx",
    "resource-allocation/DATA/FIR_Dataset_Cleaned.csv",
    "resource-allocation/DATA/FIR_Dataset.xlsx",
    "resource-allocation/accident_conversations_200.xlsx",
    "resource-allocation/emergency_logs.xlsx",
    "call-agent/Media/audio_transcriptions.csv",
    "call-agent/mtp1_eval/retune/train.jsonl",
]


def load(path: Path):
    """Return {sheet_name: df}."""
    s = path.suffix.lower()
    if s in (".xlsx", ".xls"):
        xl = pd.ExcelFile(path)
        return {sh: xl.parse(sh, nrows=MAX_ROWS) for sh in xl.sheet_names}
    if s == ".csv":
        return {"-": pd.read_csv(path, nrows=MAX_ROWS, low_memory=False)}
    if s == ".jsonl":
        rows = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
        return {"-": pd.json_normalize(rows)}
    return {}


def describe(df: pd.DataFrame) -> None:
    n = len(df)
    for col in df.columns:
        s = df[col]
        nn = s.notna().sum()
        fill = nn / n if n else 0
        try:
            nu = s.nunique(dropna=True)
        except TypeError:
            nu = -1
        # is this free text? average length of string values
        avglen = 0
        if s.dtype == object:
            strs = s.dropna().astype(str)
            avglen = int(strs.str.len().mean()) if len(strs) else 0

        kind = "TEXT" if avglen >= 40 else ("LABEL" if 1 < nu <= 60 else "id/num")
        print(f"    {str(col)[:38]:<38} fill={fill:5.1%}  uniq={str(nu):>7}  "
              f"avglen={avglen:>5}  [{kind}]")

        if kind == "LABEL" and nu > 0:
            top = s.dropna().astype(str).value_counts().head(6)
            vals = "; ".join(f"{k[:26]}({v})" for k, v in top.items())
            print(f"        top: {vals}")
        elif kind == "TEXT":
            ex = s.dropna().astype(str).iloc[0][:180].replace("\n", " / ")
            print(f"        e.g.: {ex}")


def main() -> None:
    for rel in FILES:
        p = ROOT / rel
        if not p.exists():
            print(f"\n### MISSING {rel}")
            continue
        print("\n" + "=" * 100)
        print(f"### {rel}   ({p.stat().st_size/1e6:.1f} MB)")
        print("=" * 100)
        try:
            sheets = load(p)
        except Exception as e:
            print(f"    !! could not read: {type(e).__name__}: {e}")
            continue
        for name, df in sheets.items():
            print(f"\n  -- sheet '{name}'  rows={len(df)}{' (capped)' if len(df)==MAX_ROWS else ''}"
                  f"  cols={len(df.columns)}")
            describe(df)


if __name__ == "__main__":
    main()
