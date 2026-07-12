"""
Confirm what the mislabelled columns in the dispatch file actually contain.

    python confirm.py jan2019.xlsx

The evidence so far says the column LABELLED 'LP Differen-ce (Min.) (E-D)' actually
holds POLICE STATION NAMES (187 distinct, 97% of them matching the station names in the
call log). Before I rebuild the optimizer on that assumption, let's look.

This prints station names and time formats. Those are not personal data — no names,
addresses, or phone numbers are shown.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pandas as pd

SUSPECT = ["LP Differen-ce", "Column5", "Column6", "DCR Time", "Police\nStation",
           "MPV Reach Time", "Nature of Call"]


def norm(c) -> str:
    return re.sub(r"\s+", " ", str(c)).strip()


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit("usage: python confirm.py jan2019.xlsx")
    d = pd.read_excel(Path(sys.argv[1]), sheet_name=0)
    d.columns = [norm(c) for c in d.columns]

    for want in SUSPECT:
        col = next((c for c in d.columns if norm(want).lower() in c.lower()), None)
        if col is None:
            continue
        s = d[col].dropna().astype(str).str.strip()
        s = s[s != ""]
        if s.empty:
            print(f"--- {col!r}: EMPTY\n")
            continue
        vc = s.value_counts()
        print(f"--- COLUMN LABELLED {col!r}")
        print(f"    {len(s):,} filled · {s.nunique():,} distinct")
        print(f"    10 most common values:")
        for v, n in vc.head(10).items():
            print(f"      {str(v)[:52]:<54} x{n:,}")
        print()

    # Does the station-like column line up with the 174 stations we have coordinates for?
    psll = Path("../text-analyzer/Data/PSLL.xlsx")
    if psll.exists():
        p = pd.read_excel(psll)
        names = set(p.iloc[:, 0].dropna().astype(str).str.strip().str.upper())
        print("=" * 66)
        print(f"MATCH AGAINST THE {len(names)} STATIONS THAT HAVE COORDINATES")
        print("=" * 66)
        for c in d.columns:
            s = set(d[c].dropna().astype(str).str.strip().str.upper())
            if len(s) < 20:
                continue
            hit = s & names
            if len(hit) >= 20:
                print(f"  {c!r}")
                print(f"    {len(hit)} of its {len(s)} values are known station names "
                      f"-> {len(hit)/len(names):.0%} of the 174 stations covered")
                rows = d[c].astype(str).str.strip().str.upper().isin(names).sum()
                print(f"    {rows:,} of {len(d):,} rows ({rows/len(d):.0%}) would get "
                      f"coordinates from this column")
                print()


if __name__ == "__main__":
    main()
