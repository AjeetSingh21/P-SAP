"""
Answer the four questions peek.py raised. Run this next.

    python probe.py call_log_2019_challan.xlsx jan2019.xlsx

1. Is the dispatch file's header row misaligned? (Column1..Column6 full, named columns
   empty = yes.) Tries each candidate header row and reports which one looks sane.
2. How many rows have BOTH the text and the label? That is the trainable set.
3. Is the label leaky — does 'Nature of Call' appear inside the text?
4. What can we actually measure: the queue delay (B-A), the travel time (C-B), the fleet.

Prints counts and rates only. No rows of your data.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pandas as pd

pd.options.mode.chained_assignment = None


def norm(c) -> str:
    return re.sub(r"\s+", " ", str(c)).strip()


def find_header_row(path: Path, sheet=0, max_try: int = 6) -> int:
    """Excel files with two-row/merged headers get read with the wrong row.

    The tell is placeholder names ('Column1', 'Unnamed: 3'). Score each candidate header
    row by how many columns get a real name, and take the best.
    """
    best, best_score = 0, -1
    print("HEADER ROW DETECTION")
    print("-" * 70)
    for h in range(max_try):
        try:
            df = pd.read_excel(path, sheet_name=sheet, header=h, nrows=50)
        except Exception:
            continue
        cols = [norm(c) for c in df.columns]
        junk = sum(bool(re.match(r"^(Unnamed|Column)\s*:?\s*\d*$", c)) or not c
                   for c in cols)
        real = len(cols) - junk
        # a good header row: many real names, and the data below it is mostly non-empty
        fill = float(df.notna().mean().mean())
        score = real - junk + 3 * fill
        print(f"  header={h}:  {real:>2} real names, {junk:>2} placeholders, "
              f"{fill:.0%} filled   score {score:.1f}")
        if score > best_score:
            best, best_score = h, score
    print(f"\n  -> best header row: {best}\n")
    return best


def show_columns(df: pd.DataFrame, title: str) -> None:
    print(f"{title}  ({len(df):,} rows, {len(df.columns)} cols)")
    print("-" * 70)
    for i, c in enumerate(df.columns):
        s = df[c]
        print(f"  {i:>2}  {norm(c)[:42]:<44} {s.notna().mean():>5.0%} filled  "
              f"{s.nunique(dropna=True):>7,} unique")
    print()


def col_like(df: pd.DataFrame, *words: str):
    """Find a column whose name contains all the given words (case-insensitive)."""
    for c in df.columns:
        n = norm(c).lower()
        if all(w.lower() in n for w in words):
            return c
    return None


def parse_time(s: pd.Series) -> pd.Series:
    return pd.to_datetime(s, errors="coerce", format="mixed", dayfirst=True)


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    if len(args) < 2:
        raise SystemExit("usage: python probe.py <call_log.xlsx> <dispatch.xlsx>")
    call_path, disp_path = Path(args[0]), Path(args[1])

    print("=" * 70)
    print("PROBE — dispatch file")
    print("=" * 70)
    h = find_header_row(disp_path)
    d = pd.read_excel(disp_path, sheet_name=0, header=h)
    d.columns = [norm(c) for c in d.columns]
    show_columns(d, f"DISPATCH FILE with header={h}")

    # ---------------------------------------------------------------- 2. trainable set
    print("=" * 70)
    print("2. IS THERE A TRAINABLE SET INSIDE THE DISPATCH FILE?")
    print("=" * 70)
    nature = col_like(d, "nature")
    addinfo = col_like(d, "add_info") or col_like(d, "add", "info")
    addr = col_like(d, "incident_addr")

    if nature is None:
        print("  no 'Nature of Call' column found — stop here and tell me.")
        return

    for text_col in [c for c in (addinfo, addr) if c]:
        both = d[nature].notna() & d[text_col].notna() & \
               (d[text_col].astype(str).str.strip() != "")
        n = int(both.sum())
        print(f"  rows with BOTH {text_col!r} and {nature!r}: {n:,}")
        if n < 200:
            print("     -> too few to train on.")
            continue

        sub = d.loc[both, [text_col, nature]]
        txt = sub[text_col].astype(str).str.upper()
        lab = sub[nature].astype(str).str.strip().str.upper()

        # 3. LEAKAGE — the check that killed sample1000
        leak = sum(l in t for t, l in zip(txt, lab)) / len(sub)
        vc = lab.value_counts()
        maj = float(vc.iloc[0] / vc.sum())
        words = txt.str.split().str.len()
        starts = txt.str.split().str[:4].str.join(" ")
        tmpl = float(starts.value_counts().iloc[0] / len(starts))

        print(f"     classes            : {lab.nunique()}")
        print(f"     majority class     : {maj:.1%}  (the baseline to beat)")
        print(f"     LEAKAGE            : {leak:.1%}  "
              f"{'<-- LEAKY, unusable' if leak >= 0.20 else '<-- clean'}")
        print(f"     text length        : {words.mean():.0f} words avg")
        print(f"     repeated openings  : {tmpl:.1%}  "
              f"{'<-- templated' if tmpl > 0.30 else '<-- looks human-written'}")
        print()

    # ---------------------------------------------------------------- 4. what we can measure
    print("=" * 70)
    print("4. WHAT THE DISPATCH FILE LETS US MEASURE")
    print("=" * 70)
    a = col_like(d, "received") or col_like(d, "pa-100")
    b = col_like(d, "dispatched")
    c = col_like(d, "reach")
    sign = col_like(d, "call-sign") or col_like(d, "mpv no")
    ps = col_like(d, "police", "station") or col_like(d, "ps_name")

    if sign:
        s = d[sign].dropna().astype(str).str.strip().str.upper()
        s = s[s != ""]
        print(f"  FLEET  : {s.nunique():,} distinct call-signs over {len(s):,} dispatches")
        busiest = s.value_counts()
        print(f"           busiest unit handled {int(busiest.iloc[0]):,} calls; "
              f"median unit {int(busiest.median()):,}")

    if a and b:
        ta, tb = parse_time(d[a]), parse_time(d[b])
        q = (tb - ta).dt.total_seconds() / 60
        q = q[(q >= 0) & (q < 24 * 60)]
        print(f"\n  QUEUE DELAY (B-A): {len(q):,} usable rows")
        if len(q):
            print(f"           median {q.median():.1f} min · p90 {q.quantile(.9):.1f} min")
            print("           ^ this is how long a call waits for a free unit.")
            print("             It is exactly what MEXCLP's busy fraction q models,")
            print("             and until now I have had to ASSUME it.")

    if b and c:
        tb, tc = parse_time(d[b]), parse_time(d[c])
        t = (tc - tb).dt.total_seconds() / 60
        t = t[(t >= 0) & (t < 24 * 60)]
        print(f"\n  TRAVEL TIME (C-B): {len(t):,} usable rows "
              f"({len(t)/len(d):.1%} of the file)")
        if len(t):
            print(f"           median {t.median():.1f} min · p90 {t.quantile(.9):.1f} min")
            print("           ^ PURE travel, with the queueing already separated out.")
            print("             This is what fixes the 14.6 km/h lower-bound asterisk.")

    if ps:
        p = d[ps].dropna().astype(str).str.strip()
        p = p[p != ""]
        print(f"\n  STATIONS: {p.nunique():,} distinct in {len(p):,} rows "
              f"-> joins to the 174 station coordinates (geography!)")
    else:
        print("\n  STATIONS: no usable police-station column -> no geography from this file.")

    # ---------------------------------------------------------------- call log join
    print("\n" + "=" * 70)
    print("5. DOES THE CALL LOG JOIN TO THE DISPATCH FILE?")
    print("=" * 70)
    cl = pd.read_excel(call_path, sheet_name=0)
    cl.columns = [norm(c) for c in cl.columns]

    def keys(s):
        return set(s.dropna().astype(str).str.strip().str.upper()) - {"", "NAN", "0"}

    found = False
    for c1 in cl.columns:
        k1 = keys(cl[c1])
        if len(k1) < 50:
            continue
        for c2 in d.columns:
            k2 = keys(d[c2])
            if len(k2) < 50:
                continue
            sh = k1 & k2
            if len(sh) < 50:
                continue
            cov = len(sh) / min(len(k1), len(k2))
            if cov >= 0.10:
                print(f"  {c1!r}  <->  {c2!r}   {cov:.0%} match, {len(sh):,} shared")
                found = True
    if not found:
        print("  No usable join key between the two files.")
    print("\nCounts only. Nothing above is a row of your data.")


if __name__ == "__main__":
    main()
