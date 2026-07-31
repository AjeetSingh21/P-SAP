"""Merge the January and February 2019 dispatch logs into one training file.

WHY
---
The shipped policy is learned from jan2019 alone — 77,342 incidents. feb2019 sits in
the same project, unused, with **204,549** incidents: 2.6x more, 97 categories against
91, and 196 police stations. FINDINGS.md already records it as usable with zero overlap
against January. Learning a life-safety policy from the smaller of two available months,
when both are the same schema from the same control room, is leaving evidence on the
floor.

Combined: 281,891 incidents.

THE COLUMN NAMES DIFFER BY A NEWLINE
------------------------------------
January's export wraps its headers — "Call Passed to MPV No.\\n(Call-Sign)" — and
February's does not. Same column, same control room, different line breaks, so a naive
concat produces two half-filled columns instead of one full one and silently halves the
data. Headers are normalised to a single space before anything is joined.

    python training-kit/combine_dispatch_logs.py
    -> training-kit/build/dispatch_jan_feb_2019.csv
"""
import re
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
OUT = HERE / "build" / "dispatch_all_logs.csv"

SOURCES = [
    HERE / "C.Files.deidentified" / "jan2019__Sheet1.csv",
    HERE / "C.Files.deidentified" / "call_flow_feb2019__extracted.csv",
    # 2018 IS THE ONE THAT MATTERS FOR FATAL CRASHES, and it was unused.
    #
    # It holds accident calls only - three categories, no crime or fire - so at first
    # glance it looks like a narrower version of the 2019 logs. It is the opposite where
    # it counts. ACCIDENT FATAL incidents:
    #
    #     jan2019      45
    #     feb2019      74
    #     2018      1,135
    #
    # So `accident|critical` - the cell deciding how many vehicles go to a fatal crash,
    # the most consequential number in the table - was learned from 119 incidents while
    # 1,135 more sat in the same folder. Adding this is a 11x increase in evidence for
    # precisely the cell where being wrong is worst.
    HERE / "C.Files.deidentified" / "2018__all2018.csv",
]

# The four columns the policy learner needs. Everything else is dropped, which also
# drops the address and name columns — the combined file carries no personal data.
KEEP = {
    "cr.d.d.no.": "CR.D.D.No.",
    "nature of call": "Nature of Call",
    "call passed to mpv no. (call-sign)": "Call Passed to MPV No. (Call-Sign)",
    "call received at pa-100 (a)": "Call Received at PA-100 (A)",
}


def norm(c: str) -> str:
    return re.sub(r"\s+", " ", str(c)).strip().lower()


def main() -> None:
    frames = []
    for src in SOURCES:
        if not src.exists():
            print(f"  missing, skipped: {src.name}")
            continue
        df = pd.read_csv(src, low_memory=False)
        df.columns = [norm(c) for c in df.columns]
        have = {k: v for k, v in KEEP.items() if k in df.columns}
        if len(have) < len(KEEP):
            print(f"  {src.name}: missing {set(KEEP) - set(have)} — skipped")
            continue
        sub = df[list(have)].rename(columns=have)
        sub["source"] = src.stem
        frames.append(sub)
        print(f"  {src.name:<42} {len(sub):>8,} rows  "
              f"{sub['CR.D.D.No.'].nunique():>8,} incidents")

    if not frames:
        raise SystemExit("nothing to combine")

    d = pd.concat(frames, ignore_index=True)

    # Zero overlap is claimed in FINDINGS.md; assert it rather than trust it, because a
    # duplicated incident would weight that incident twice in the learned table.
    dupes = d["CR.D.D.No."].duplicated(keep=False) & d.duplicated(
        subset=["CR.D.D.No.", "Call Passed to MPV No. (Call-Sign)"], keep="first")
    if dupes.any():
        print(f"\n  dropped {int(dupes.sum()):,} duplicate incident/unit pairs")
        d = d[~dupes]

    OUT.parent.mkdir(parents=True, exist_ok=True)
    d.to_csv(OUT, index=False, encoding="utf-8")

    print(f"\n  combined: {len(d):,} rows, {d['CR.D.D.No.'].nunique():,} incidents, "
          f"{d['Nature of Call'].nunique()} categories")
    print(f"  wrote {OUT}")
    print("\n  Learn from it with:")
    print(f'    python training-kit/learn_dispatch_policy.py "{OUT}" \\')
    print('      --type-col "Nature of Call" --group-col "CR.D.D.No." \\')
    print('      --unit-id-col "Call Passed to MPV No. (Call-Sign)" \\')
    print('      --unit-kind police_vehicle --severity-from-type --percentile 90')


if __name__ == "__main__":
    main()
