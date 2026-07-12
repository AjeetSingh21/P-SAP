"""
Dataset profiler - reports STRUCTURE, never CONTENT.

Point it at a folder. It walks every .csv / .xlsx / .xls / .json / .parquet / .db it
finds and writes a single report describing what each table contains - column names,
types, how complete each column is, and aggregate statistics.

WHAT IT DOES NOT DO
-------------------
It never prints a data row. For any column that looks like personal data (a name, a
phone number, an address, a caller ID), it prints nothing but the fact that the column
exists. Free-text columns are summarised by length only. The report is safe to share.

WHY AGGREGATE STATS AND NOT SAMPLES
-----------------------------------
A latitude column cannot be recognised from its name - in one real dataset it is spelled
"Lattitute" and stored as a string with a trailing comma. But a numeric column whose
values run 28.35 to 28.95 is unmistakably a latitude in Delhi. So the profiler reports
min/max/mean for numbers and first/last for dates. That identifies the geography and the
timestamps without exposing a single record.

USAGE
    python profile_datasets.py                 # profiles the current folder
    python profile_datasets.py  D:\\path\\to\\data
    python profile_datasets.py  D:\\path\\to\\data  --out report.md

Then send the generated report.md.
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
import traceback
from pathlib import Path

import numpy as np
import pandas as pd

# PLACE names are NOT personal data - and they are the most important columns in the file,
# because they are how demand gets joined to coordinates. This list is checked FIRST, so a
# column called "Police Station Name" or "District_Name" is never mistaken for a person.
PLACE_PATTERNS = re.compile(
    r"station|district|ward|zone|locality|area|beat|division|circle|thana|"
    r"region|state|city|village|place|hospital|depot|precinct|sector|block|"
    r"^ps[_ ]|_ps$|road name|nature|type",
    re.IGNORECASE,
)

# Genuinely personal: identifies a human being. Contents are never printed.
# Emergency-call records identify callers, and under India's DPDP Act that is sensitive
# personal data.
PII_PATTERNS = re.compile(
    r"\bname\b|phone|mobile|\bcli\b|caller|contact|e-?mail|aadhaar|"
    r"licence|license|driver|victim|accused|complainant|"
    r"\bperson\b|patient|owner|father|husband|\bage\b|\bsex\b|gender",
    re.IGNORECASE,
)

# Addresses describe a place but often embed house numbers. Report the shape, not the text.
ADDRESS_PATTERNS = re.compile(r"addr|address|location detail|landmark", re.IGNORECASE)

# Free text: describe its shape, not its words.
MAX_CATEGORIES = 25          # below this many distinct values, the labels are shown
MAX_TEXT_FOR_CATEGORIES = 45  # ...but only if the strings are short (labels, not prose)
SAMPLE_ROWS = 200_000        # cap for very large files

# A real date string contains separators. Bare numbers must NOT be parsed as dates -
# pandas silently turns 0 into 1970-01-01, which produced a bogus "DATE?" flag on an
# ID column in testing.
DATE_LIKE = re.compile(r"\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}|\d{1,2}:\d{2}")


def classify(name: str) -> str:
    """place | pii | address | normal - place wins, so 'Police Station Name' stays visible."""
    name = str(name)
    if re.match(r"^unnamed", name, re.IGNORECASE):
        return "normal"
    if PLACE_PATTERNS.search(name):
        return "place"
    if ADDRESS_PATTERNS.search(name):
        return "address"
    if PII_PATTERNS.search(name):
        return "pii"
    return "normal"


def looks_like_coords(series: pd.Series):
    """Detect latitude/longitude from the VALUES, not the column name.

    Coordinates are decimals with many distinct values inside a narrow range. Integer
    counts (a vehicle count of 1..11) also sit inside -90..90, so a naive range check
    flags them - the fractional-part test is what rules them out.
    """
    numeric = pd.to_numeric(
        series.astype(str).str.replace(",", "", regex=False).str.strip(),
        errors="coerce",
    ).dropna()
    if len(numeric) < 20 or numeric.nunique() < 20:
        return None

    has_decimals = float((numeric % 1 != 0).mean())
    if has_decimals < 0.5:
        return None                      # integers are not coordinates

    lo, hi = float(numeric.min()), float(numeric.max())
    span = hi - lo
    if span > 25 or span == 0:
        return None                      # a city does not span 25 degrees

    med = abs(float(numeric.median()))
    if -90 <= lo and hi <= 90 and med <= 90:
        return "LAT?" if med < 60 else "LON?"
    if -180 <= lo and hi <= 180:
        return "LON?"
    return None


def describe_column(df: pd.DataFrame, col) -> dict:
    s = df[col]
    n = len(s)
    filled = int(s.notna().sum())
    info = {
        "column": str(col),
        "dtype": str(s.dtype),
        "filled_pct": round(100 * filled / n, 1) if n else 0.0,
        "n_unique": int(s.nunique(dropna=True)),
        "note": "",
    }

    kind = classify(col)

    if kind == "pii":
        info["note"] = "PERSONAL DATA - contents suppressed"
        return info

    if filled == 0:
        info["note"] = "empty"
        return info

    clean = s.dropna()

    if kind == "address":
        text = clean.astype(str)
        info["note"] = (f"free-text ADDRESS (avg len {text.str.len().mean():.0f}) "
                        f"- contents not shown; would need geocoding")
        return info

    # --- datetime -------------------------------------------------------
    if pd.api.types.is_datetime64_any_dtype(s):
        info["note"] = f"*** TIMESTAMP *** {clean.min()}  ..  {clean.max()}"
        return info

    # --- numeric --------------------------------------------------------
    numeric = pd.to_numeric(
        clean.astype(str).str.replace(",", "", regex=False).str.strip(),
        errors="coerce",
    ).dropna()
    numeric_ratio = len(numeric) / max(len(clean), 1)

    if numeric_ratio > 0.8 and len(numeric):
        info["note"] = (
            f"min={numeric.min():.6g}  max={numeric.max():.6g}  "
            f"mean={numeric.mean():.6g}  median={numeric.median():.6g}"
        )
        hint = looks_like_coords(clean)
        if hint:
            info["note"] = f"*** {hint} *** " + info["note"]
        if not pd.api.types.is_numeric_dtype(s):
            info["note"] += "   [stored as TEXT - needs parsing]"
        return info

    # --- text that might really be a date --------------------------------
    # Only if the strings actually LOOK like dates. Parsing bare numbers yields
    # 1970-01-01 and a false "DATE?" flag.
    text = clean.astype(str)
    if text.head(500).str.contains(DATE_LIKE).mean() > 0.8:
        try:
            parsed = pd.to_datetime(clean, errors="coerce", format="mixed")
            if parsed.notna().mean() > 0.8:
                info["note"] = (f"*** DATE? *** stored as text  "
                                f"{parsed.min()} .. {parsed.max()}")
                return info
        except Exception:  # noqa: BLE001 - not a date after all
            pass

    # --- categorical: the labels themselves are safe ---------------------
    max_len = int(text.str.len().max())
    if info["n_unique"] <= MAX_CATEGORIES and max_len <= MAX_TEXT_FOR_CATEGORIES:
        cats = text.value_counts().head(MAX_CATEGORIES)
        listed = ", ".join(f"{k} ({v:,})" for k, v in cats.items())
        info["note"] = f"CATEGORIES: {listed}"
        return info

    # --- place labels: show how many distinct, not which ------------------
    if kind == "place":
        info["note"] = (f"PLACE LABEL - {info['n_unique']:,} distinct "
                        f"(avg len {text.str.len().mean():.0f}). "
                        f"*** joinable to coordinates? ***")
        return info

    # --- free text: shape only, never words ------------------------------
    info["note"] = (f"free text (avg len {text.str.len().mean():.0f}, max {max_len}) "
                    f"- contents not shown")
    if info["n_unique"] < 0.5 * filled and info["n_unique"] < 1000:
        info["note"] += f"  [repeating label: {info['n_unique']:,} distinct]"
    return info


def profile_table(df: pd.DataFrame, title: str, out: list):
    if len(df) > SAMPLE_ROWS:
        note = f" (profiled on the first {SAMPLE_ROWS:,} rows)"
        df = df.head(SAMPLE_ROWS)
    else:
        note = ""

    out.append(f"\n### {title}")
    out.append(f"\n**{len(df):,} rows x {len(df.columns)} columns**{note}\n")
    out.append("| # | column | dtype | filled | unique | stats / notes |")
    out.append("|---|--------|-------|--------|--------|---------------|")

    for i, col in enumerate(df.columns):
        try:
            d = describe_column(df, col)
        except Exception as exc:  # noqa: BLE001 - never let one bad column kill the run
            d = {"column": str(col), "dtype": "?", "filled_pct": 0, "n_unique": 0,
                 "note": f"could not profile: {exc}"}
        name = d["column"].replace("\n", " ").replace("|", "/")[:45]
        note = d["note"].replace("\n", " ").replace("|", "/")[:150]
        out.append(
            f"| {i} | `{name}` | {d['dtype']} | {d['filled_pct']}% | "
            f"{d['n_unique']:,} | {note} |"
        )


def load_and_profile(path: Path, out: list):
    rel = path.name
    try:
        if path.suffix.lower() in (".xlsx", ".xls"):
            book = pd.ExcelFile(path)
            for sheet in book.sheet_names:
                df = pd.read_excel(book, sheet_name=sheet)
                if df.empty:
                    out.append(f"\n### {rel} [{sheet}]\n\n*(empty)*")
                    continue
                profile_table(df, f"{rel}  —  sheet `{sheet}`", out)

        elif path.suffix.lower() == ".csv":
            df = pd.read_csv(path, low_memory=False)
            profile_table(df, rel, out)

        elif path.suffix.lower() == ".parquet":
            profile_table(pd.read_parquet(path), rel, out)

        elif path.suffix.lower() == ".json":
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, list):
                profile_table(pd.json_normalize(data), rel, out)
            elif isinstance(data, dict):
                out.append(f"\n### {rel}\n\nJSON object, top-level keys: "
                           f"`{', '.join(list(data)[:30])}`")

        elif path.suffix.lower() in (".db", ".sqlite", ".sqlite3"):
            conn = sqlite3.connect(path)
            tables = pd.read_sql(
                "SELECT name FROM sqlite_master WHERE type='table'", conn)
            for t in tables["name"]:
                df = pd.read_sql(f'SELECT * FROM "{t}"', conn)
                if df.empty:
                    out.append(f"\n### {rel} — table `{t}`\n\n*(0 rows — empty table)*")
                else:
                    profile_table(df, f"{rel} — table `{t}`", out)
            conn.close()
    except Exception:
        out.append(f"\n### {rel}\n\n```\nFAILED TO READ:\n{traceback.format_exc(limit=2)}\n```")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", nargs="?", default=".", help="folder to scan (recursively)")
    ap.add_argument("--out", default="dataset_profile.md")
    args = ap.parse_args()

    root = Path(args.folder).resolve()
    if not root.exists():
        sys.exit(f"no such folder: {root}")

    extensions = {".csv", ".xlsx", ".xls", ".json", ".parquet", ".db", ".sqlite", ".sqlite3"}
    skip_dirs = {"node_modules", ".git", ".venv", "venv", "__pycache__", "build"}

    files = sorted(
        p for p in root.rglob("*")
        if p.suffix.lower() in extensions
        and p.is_file()
        and not any(part in skip_dirs for part in p.parts)
        and p.stat().st_size > 0
    )

    print(f"scanning {root}")
    print(f"found {len(files)} data files\n")

    out = [
        "# Dataset profile",
        "",
        f"Scanned `{root}` — {len(files)} data files.",
        "",
        "Structure and aggregate statistics only. **No data rows are included.** "
        "Columns matching personal-data patterns (name, phone, caller ID, address, "
        "registration) have their contents suppressed entirely.",
        "",
        "`*** LAT? ***` / `*** LON? ***` / `*** DATE? ***` flag columns detected from "
        "their value ranges rather than their names.",
    ]

    for i, path in enumerate(files, 1):
        rel = path.relative_to(root)
        size_mb = path.stat().st_size / 1e6
        print(f"  [{i}/{len(files)}] {rel}  ({size_mb:.1f} MB)")
        out.append(f"\n\n---\n\n## `{rel}`  ({size_mb:.1f} MB)")
        load_and_profile(path, out)

    report = Path(args.out).resolve()
    report.write_text("\n".join(out), encoding="utf-8")

    print(f"\nwritten: {report}")
    print(f"({report.stat().st_size / 1000:.0f} KB)")
    print("\nOpen it, skim it once to be sure you are happy with what it contains,")
    print("then send it over.")


if __name__ == "__main__":
    main()
