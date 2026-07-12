"""
Look at a data file and describe it. Run this before anything else.

    python peek.py mydata.xlsx
    python peek.py file1.xlsx file2.xlsx      # also tests whether they JOIN

It prints the exact column names (including ugly ones with line breaks or stray
quotes), their types, how full they are, and how many distinct values they hold.

It never prints a row of your data. Names, addresses, and phone numbers stay on your
machine — the output is counts and column names only, so it is safe to share.

When given two files it also hunts for a join key: for every pair of columns it
compares the actual values and reports how much they overlap. That is what tells us
whether the complaint text in one file can be linked to the dispatch record in the
other.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

MAX_PAIRS_SHOWN = 8


def read_any(path: Path) -> dict[str, pd.DataFrame]:
    """Return {sheet_name: df}. Handles xlsx/xls/csv/parquet, single or multi-sheet."""
    if path.suffix.lower() in {".xlsx", ".xls"}:
        sheets = pd.read_excel(path, sheet_name=None)   # None = every sheet
        return sheets
    if path.suffix.lower() == ".csv":
        return {"(csv)": pd.read_csv(path, low_memory=False)}
    if path.suffix.lower() == ".parquet":
        return {"(parquet)": pd.read_parquet(path)}
    raise SystemExit(f"Don't know how to read {path.suffix} files.")


def describe(name: str, df: pd.DataFrame) -> None:
    print("=" * 78)
    print(f"FILE/SHEET: {name}")
    print(f"rows: {len(df):,}   columns: {len(df.columns)}")
    print("=" * 78)
    print(f"{'#':<4}{'COLUMN NAME (exact)':<44}{'TYPE':<10}{'FILLED':<9}{'UNIQUE'}")
    print("-" * 78)
    for i, col in enumerate(df.columns):
        s = df[col]
        filled = f"{s.notna().mean():.0%}"
        uniq = s.nunique(dropna=True)
        # repr() so line breaks and stray quotes inside the header are visible
        shown = repr(str(col))
        if len(shown) > 42:
            shown = shown[:39] + "..."
        print(f"{i:<4}{shown:<44}{str(s.dtype):<10}{filled:<9}{uniq:,}")
    print()

    # Which columns look like free text a human typed? That is what a model can learn from.
    print("Likely FREE-TEXT columns (what the model would read):")
    found = False
    for col in df.columns:
        s = df[col].dropna().astype(str)
        if s.empty:
            continue
        words = s.str.split().str.len()
        if words.mean() >= 5 and s.nunique() > 0.5 * len(s):
            print(f"  - {str(col)!r}   (~{words.mean():.0f} words avg, "
                  f"{s.nunique():,} distinct)")
            found = True
    if not found:
        print("  none - no column looks like a written sentence")
    print()


def join_report(a_name: str, a: pd.DataFrame, b_name: str, b: pd.DataFrame) -> None:
    """Find columns whose VALUES overlap — the real test of whether two files join."""
    print("=" * 78)
    print(f"JOIN TEST:  {a_name}   <-->   {b_name}")
    print("=" * 78)

    def keyset(s: pd.Series) -> set[str]:
        return set(s.dropna().astype(str).str.strip().str.upper()) - {"", "NAN", "0"}

    def is_row_index(s: pd.Series) -> bool:
        """A bare 0..n-1 counter. It will 'match' any other integer column by accident."""
        v = s.dropna()
        if v.empty or not pd.api.types.is_integer_dtype(v):
            return False
        return set(v) == set(range(len(v))) or set(v) == set(range(1, len(v) + 1))

    def numeric_only(keys: set[str]) -> bool:
        return all(k.replace(".", "").replace("-", "").isdigit() for k in keys)

    pairs = []
    for ca in a.columns:
        if is_row_index(a[ca]):
            continue                      # never a join key, always a false positive
        ka = keyset(a[ca])
        if len(ka) < 10:
            continue
        for cb in b.columns:
            if is_row_index(b[cb]):
                continue
            kb = keyset(b[cb])
            if len(kb) < 10:
                continue
            shared = ka & kb
            if not shared:
                continue
            # coverage = what fraction of the SMALLER file's keys are matched
            cov = len(shared) / min(len(ka), len(kb))
            # Two plain-integer columns overlap by coincidence, not by meaning. A real
            # key (a DCR number, a call-sign, a station name) carries non-digits or is
            # highly distinctive. Flag the numeric-only case rather than trusting it.
            suspect = numeric_only(ka) and numeric_only(kb)
            pairs.append((cov, len(shared), ca, cb, len(ka), len(kb), suspect))

    if not pairs:
        print("No column pair shares any values. These two files do not join directly.")
        print()
        return

    # Trust a meaningful key over a coincidental numeric overlap, whatever the %.
    pairs.sort(key=lambda p: (not p[6], p[0]), reverse=True)

    print(f"{'MATCH':<8}{'SHARED':<10}{'COLUMN IN FILE 1':<26}{'COLUMN IN FILE 2':<26}")
    print("-" * 78)
    for cov, n, ca, cb, na, nb, suspect in pairs[:MAX_PAIRS_SHOWN]:
        flag = "  <- numbers only, may be coincidence" if suspect else ""
        print(f"{cov:>6.0%}  {n:<10,}{str(ca)[:24]:<26}{str(cb)[:24]:<26}{flag}")
    print()

    cov, n, ca, cb, _, _, suspect = pairs[0]
    if suspect:
        print(f"UNCERTAIN: the best overlap ({str(ca)!r} <-> {str(cb)!r}, {cov:.0%}) is between")
        print("two purely numeric columns, which can line up by pure chance. Only trust it")
        print("if those two columns are genuinely meant to be the same ID.")
    elif cov >= 0.5:
        print(f"STRONG JOIN: {str(ca)!r} <-> {str(cb)!r} ({cov:.0%} of keys match, {n:,} shared).")
        print("These files can be linked. That is the good outcome.")
    elif cov >= 0.1:
        print(f"PARTIAL JOIN: best is {str(ca)!r} <-> {str(cb)!r} ({cov:.0%}).")
        print("Usable, but you would lose most rows.")
    else:
        print("WEAK: values barely overlap. Probably not a real join.")
    print()


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    if not args:
        raise SystemExit(__doc__)

    loaded = []
    for a in args:
        p = Path(a)
        if not p.exists():
            raise SystemExit(f"File not found: {p}\n"
                             f"Put it in this folder and use just the file name.")
        for sheet, df in read_any(p).items():
            label = p.name if sheet in {"(csv)", "(parquet)"} else f"{p.name} [{sheet}]"
            loaded.append((label, df))
            describe(label, df)

    if len(loaded) >= 2:
        join_report(loaded[0][0], loaded[0][1], loaded[1][0], loaded[1][1])

    print("Nothing above contains a row of your data - only column names and counts.")
    print("It is safe to paste this whole output back.")


if __name__ == "__main__":
    main()
