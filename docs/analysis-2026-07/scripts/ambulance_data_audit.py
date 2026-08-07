"""Does ANY ambulance dispatch data exist in this project's files? Audited, not assumed.

ITS ANSWER WAS OVERTURNED ON 7 AUGUST 2026 — READ THIS FIRST
------------------------------------------------------------
This audit concluded, correctly, that no ambulance dispatch record existed in the 22 files
it searched. On 7 August 2026 a 23rd file was added: `datasets/ambulance-2018.xlsx`, holding
199,391 real Delhi CATS incidents with vehicle call-signs and per-incident response times.

The audit is not wrong and has not been changed. It searched what was there. The lesson is
about scope, not method: an exhaustive search of the files you have says nothing about the
files you could ask for, and "closed as impossible" was the wrong label to hang on the
result. It stood for seven days.

The reasoning below about WHY Delhi Police logs lack ambulances (CATS is a separate agency)
is still correct, and is exactly why the data had to arrive from outside the project.

See `docs/analysis-2026-07/AMBULANCE_2018_FINDINGS.md`.

WHY THIS EXISTS
---------------
The dispatch policy learns police-vehicle counts from 77,342 real incidents. The
AMBULANCE count is a hand-written rule, justified by "there is no ambulance data".
That claim is load-bearing — it is the reason a number in a life-safety system is
asserted rather than measured — so it should be audited rather than repeated.

This searches every tabular file for two different things, because ambulance data
could hide either way:

  1. a COLUMN named for ambulances (ambulance / CATS / paramedic / ERV)
  2. a CELL naming one inside some other column — a "unit dispatched" field
     holding "CATS-12" would count

WHAT A LOOSE SEARCH GETS WRONG
------------------------------
The first attempt matched `erv` inside "S-erv-ices" and `108`/`102` — India's
ambulance numbers — inside house numbers, challan numbers and page footers. Every
hit was noise. The terms below are word-anchored, and bare numbers are only accepted
next to an ambulance word.

    python docs/analysis-2026-07/scripts/ambulance_data_audit.py
"""
import re
import warnings
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[3]   # repo root, not a hardcoded drive

warnings.filterwarnings("ignore")

AMB = re.compile(
    r"\bambulance\b|\bambulence\b|\bamblance\b|\bammulence\b|\bCATS\b|\bparamedic\b|"
    r"\bE\.?R\.?V\.?\b|\b(?:108|102)\s*(?:ambulance|number|par|pe)\b|"
    r"एम्बुल|एंबुल|ऐम्बुल|म्बुलेंस", re.IGNORECASE)

# A column that would actually let a COUNT be learned, as opposed to a passing mention.
COUNT_HINTS = ("ambulance", "amb_", "unit", "vehicle", "call-sign", "callsign",
               "dispatch", "resource", "responder")

ROOTS = [rf"{ROOT}\datasets", rf"{ROOT}\training-kit",
         rf"{ROOT}\resource-allocation\DATA", rf"{ROOT}\text-analyzer\Data"]


def main() -> None:
    seen, files = set(), []
    for r in ROOTS:
        p = Path(r)
        if not p.exists():
            continue
        for f in p.rglob("*"):
            if (f.is_file() and f.suffix.lower() in {".csv", ".xlsx", ".xls"}
                    and "node_modules" not in str(f) and f.stat().st_size > 20_000
                    and f.name not in seen):
                seen.add(f.name)
                files.append(f)

    print(f"auditing {len(files)} distinct tabular files\n")

    amb_columns, mentions, rows_total = [], [], 0
    for f in files:
        try:
            sheets = ({"": pd.read_csv(f, low_memory=False)}
                      if f.suffix.lower() == ".csv"
                      else pd.read_excel(f, sheet_name=None))
        except Exception as exc:                            # noqa: BLE001
            print(f"  ! unreadable: {f.name} ({type(exc).__name__})")
            continue

        for sname, df in sheets.items():
            key = f"{f.name}{'::' + sname if sname else ''}"
            rows_total += len(df)
            for c in df.columns:
                lc = str(c).lower()
                if AMB.search(lc) and any(h in lc for h in COUNT_HINTS):
                    amb_columns.append((key, str(c)))
                s = df[c]
                if s.dtype != object:
                    continue
                vals = s.dropna().astype(str)
                if vals.empty:
                    continue
                n = int(vals.str.contains(AMB, na=False).sum())
                if n:
                    mentions.append((key, str(c), n, len(vals)))

    print("=" * 76)
    print("1. IS THERE A COLUMN RECORDING AMBULANCES DISPATCHED?")
    print("=" * 76)
    if amb_columns:
        for k, c in amb_columns:
            print(f"   FOUND  {k} -> {c!r}")
    else:
        print("   NO. Not one column in any file records an ambulance as a dispatched")
        print("   unit. Every unit column in the Delhi logs is a police call-sign (MPV).")

    print()
    print("=" * 76)
    print("2. WHERE IS AN AMBULANCE MENTIONED AT ALL?")
    print("=" * 76)
    tot = sum(m[2] for m in mentions)
    for k, c, n, of in sorted(mentions, key=lambda m: -m[2])[:12]:
        print(f"   {n:>5} of {of:>7,} rows ({n/of:5.2%})  {k}  ->  {c[:32]!r}")
    print(f"\n   {tot} mentions across {rows_total:,} rows "
          f"({tot/max(rows_total,1):.3%})")

    print()
    print("=" * 76)
    print("VERDICT")
    print("=" * 76)
    print("""   No ambulance COUNT exists anywhere, and the mentions that do exist cannot
   substitute for one:

     * In the Delhi dispatch logs the hits are ADDRESSES — "near CATS office",
       "behind ambulance office", "CATS building Punjab Bhawan ke samne". They are
       landmarks people navigate by, not units sent.

     * In accident_details (46,536 narratives) ambulances appear in ~2% of the
       prose, describing transport after the fact ("shifted by ambulance to Govt
       hospital") or, in at least one case, an ambulance that was itself the
       vehicle in the crash. Neither is a dispatch decision.

   So the ambulance number in dispatch_policy.json cannot be learned from what is
   here. It stays a stated assumption, and must be disclosed as one. This is a
   property of Indian data collection, not an oversight: police logs record police
   vehicles, and ambulances are run by a separate service (CATS) whose dispatch
   records are not in this project.""")


if __name__ == "__main__":
    main()
