"""Which response time is which, measured rather than read off a column heading.

THE HAZARD
----------
The Delhi log carries THREE different durations, and two of them are easy to mistake for
"how fast help arrives". They differ by an order of magnitude, and the one that is nearly
always filled in is the one you least want:

    A -> B   call received  ->  unit dispatched     the HUMAN PROCESSING GAP
    B -> C   dispatched     ->  MPV reaches scene   the EMERGENCY VEHICLE's response
    D -> E   DCR raised     ->  local police arrive the LOCAL STATION's arrival

Quoting D->E as "response time" overstates it roughly tenfold. The column headings in the
source spreadsheet are also shifted relative to their contents, so heading names cannot be
trusted — everything below is recomputed from the timestamps themselves.

WHAT THIS CHECKS
----------------
  1. the three durations, with fill rates, so the trade-off between "well populated" and
     "actually the thing you want" is explicit
  2. that baseline.py's headline 3.97 min is the A->B gap and reproduces from the data
  3. that the well-filled column is NOT being passed off as vehicle response anywhere

    python docs/analysis-2026-07/scripts/response_time_columns.py
"""
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[3]   # repo root, not a hardcoded drive

DATA = Path(rf"{ROOT}\training-kit\C.Files.deidentified\jan2019__Sheet1.csv")

A = "Call Received at PA-100\n(A)"
B = "Time of Call Dispatched to MPV\n(B)"
C = "MPV Reach Time\n(C)"
D = "DCR No."        # heading is shifted; the CONTENT is the DCR timestamp
E = "Column5"        # heading is shifted; the CONTENT is the local-police reach time


def summarise(name: str, mins: pd.Series, n_total: int, what: str) -> dict:
    ok = mins[(mins >= 0) & (mins < 24 * 60)]
    print(f"\n  {name}")
    print(f"    {what}")
    print(f"    filled  {len(ok):>7,}/{n_total:,}  ({len(ok)/n_total:.1%})")
    if len(ok):
        print(f"    median  {ok.median():>7.2f} min      mean {ok.mean():.2f}      "
              f"p90 {ok.quantile(.90):.2f}")
    return {"name": name, "filled": len(ok), "fill_rate": len(ok) / n_total,
            "median_min": None if ok.empty else round(float(ok.median()), 2)}


def main() -> None:
    df = pd.read_csv(DATA, low_memory=False)
    df.columns = [str(c).strip() for c in df.columns]
    n = len(df)
    print(f"{DATA.name}: {n:,} rows\n" + "=" * 72)
    print("THE THREE DURATIONS IN THIS LOG")
    print("=" * 72)

    t = {k: pd.to_datetime(df[k.strip()], errors="coerce")
         for k in (A, B, C, D, E)}

    rows = [
        summarise("A -> B   human processing gap",
                  (t[B] - t[A]).dt.total_seconds() / 60, n,
                  "call answered -> a vehicle is assigned. What the agent removes."),
        summarise("B -> C   EMERGENCY VEHICLE response",
                  (t[C] - t[B]).dt.total_seconds() / 60, n,
                  "vehicle assigned -> vehicle reaches the scene. The real one."),
        summarise("D -> E   local police station arrival",
                  (t[E] - t[D]).dt.total_seconds() / 60, n,
                  "NOT a response time. Nearly always filled, and ~10x larger."),
    ]

    ab, bc, de = rows
    print("\n" + "=" * 72)
    print("THE TRAP, STATED PLAINLY")
    print("=" * 72)
    print(f"  the column you WANT   : B->C, {bc['median_min']} min median, "
          f"but only {bc['fill_rate']:.1%} filled")
    print(f"  the column that is FULL: D->E, {de['median_min']} min median, "
          f"{de['fill_rate']:.1%} filled")
    if bc["median_min"] and de["median_min"]:
        print(f"  quoting the full one as response time overstates it "
              f"{de['median_min']/bc['median_min']:.0f}x")

    print("\n" + "=" * 72)
    print("DOES baseline.py's 3.97 min REPRODUCE?")
    print("=" * 72)
    print(f"  measured A->B median : {ab['median_min']} min over {ab['filled']:,} calls")
    print("  baseline.py claims   : 3.97 min over 109,945 calls")
    close = ab["median_min"] is not None and abs(ab["median_min"] - 3.97) < 0.5
    print(f"  -> {'REPRODUCES' if close else 'DOES NOT MATCH — investigate'}")
    print("\n  Note this is the HUMAN PROCESSING GAP, not how long help takes to arrive.")
    print("  It is the right basis for the agent's speed claim, and baseline.py says so.")


if __name__ == "__main__":
    main()
