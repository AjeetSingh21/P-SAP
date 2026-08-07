"""Extract the structured fields from the 500 Bengaluru FIRs, and measure what is reliable.

WHY THIS EXISTS
---------------
FINDINGS.md wrote these off: "566 Bengaluru FIR PDFs - Kannada, non-Unicode font - text
extracts as mojibake". That is wrong, and it wrote off the second-largest document set in
the project. Probed directly: 20 of 20 files extract, zero mojibake characters, 21,227
genuine Kannada Unicode characters, no scanned images.

What IS true is subtler. The Kannada comes out with its vowel signs and conjuncts broken -
"ಪಪಥಮ ವರರಮಮನ" where the document reads "ಪ್ರಥಮ ವರ್ತಮಾನ". Consonants survive, diacritics do
not. So the NARRATIVE is degraded and cannot be used to test reading comprehension.

But every FIR also carries ~500 characters of clean Latin: the legal sections, both
timestamps, the station, the address, the vehicles. Those are labels, and they are exactly
the labels the Delhi 154 are scored against - IPC 279 (rash driving), 337 (hurt), 304A
(death by negligence).

WHAT THIS UNLOCKS
-----------------
  * a SECOND CITY. Everything measured in this project so far is Delhi, so nothing
    distinguishes "the system works" from "the system fits Delhi".
  * ~500 more severity-labelled road-accident records, against 154 today.
  * occurrence time AND report time on the same record, which the Delhi FIRs lack.

    python docs/analysis-2026-07/scripts/bengaluru_fir_extract.py
"""
import re
from pathlib import Path

import pandas as pd
from pypdf import PdfReader

# `ROOT` here names the FIR directory, not the repository, so the repo root gets its own
# name. Both were hardcoded to `E:\PSAP\...`, a drive that predates the repository merge.
REPO = Path(__file__).resolve().parents[3]
ROOT = REPO / "datasets" / "FIR dataset" / "fir yogesh"
OUT = REPO / "docs" / "analysis-2026-07" / "results" / "bengaluru_firs.csv"

SEC = re.compile(r"U/s-([\d(),A-Za-z\-]+)")
FIRNO = re.compile(r"\b(\d{4}/\d{4})\b")
DT = re.compile(r"(\d{2}/\d{2}/\d{4})\s*(\d{2}:\d{2}:\d{2})?")
VEH = re.compile(r"\b(KA[- ]?\d{2}[- ]?[A-Z]{1,2}[- ]?\d{3,4})\b")
DIST = re.compile(r"(\d+(?:\.\d+)?)\s*KMS?\s+TOWARDS\s+([A-Z]+)")
KANNADA = re.compile(r"[\u0C80-\u0CFF]")

# The severity ladder the Delhi set is labelled on, so the two cities score the same way.
#
# MATCHED AS PATTERNS, NOT SUBSTRINGS. The first version tested `"304A" in sections`,
# which found nothing at all and produced a confident "Bengaluru is 0% fatal" — quoted
# into FINDINGS.md and used to argue the two cities were complementary. Bengaluru writes
# the section as `304(A))`, so every one of the 11 fatal records was missed. A bare
# substring test on a legal citation is a silent zero waiting to happen: the format
# varies by state, by clerk and by form.
SEVERITY_PATTERNS = {
    "fatal":    re.compile(r"\b304\s*\(?\s*A", re.IGNORECASE),   # death by negligence
    "grievous": re.compile(r"\b338\b"),                          # grievous hurt
    "hurt":     re.compile(r"\b337\b"),                          # causing hurt
    "rash":     re.compile(r"\b279\b"),                          # rash/negligent driving
}


def parse(p: Path) -> dict:
    try:
        r = PdfReader(str(p))
        txt = "".join((pg.extract_text() or "") for pg in r.pages)
    except Exception as exc:                                # noqa: BLE001
        return {"file": p.name, "station": p.parent.name, "error": type(exc).__name__}

    secs = ",".join(SEC.findall(txt))
    dts = DT.findall(txt)
    return {
        "file": p.name,
        "station": p.parent.name,
        "fir_no": (FIRNO.search(txt) or [None])[0] if FIRNO.search(txt) else None,
        "sections": secs,
        **{k: int(bool(pat.search(secs))) for k, pat in SEVERITY_PATTERNS.items()},
        "report_date": dts[0][0] if dts else None,
        "occur_date": dts[1][0] if len(dts) > 1 else None,
        "vehicles": "|".join(dict.fromkeys(VEH.findall(txt))),
        "n_vehicles": len(set(VEH.findall(txt))),
        "km_from_ps": (DIST.search(txt).group(1) if DIST.search(txt) else None),
        "kannada_chars": len(KANNADA.findall(txt)),
        "total_chars": len(txt),
    }


def main() -> None:
    pdfs = sorted(ROOT.rglob("*.pdf"))
    print(f"parsing {len(pdfs)} Bengaluru FIRs across "
          f"{len({p.parent.name for p in pdfs})} stations\n")

    rows = [parse(p) for p in pdfs]
    df = pd.DataFrame(rows)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(OUT, index=False, encoding="utf-8")

    n = len(df)
    err = int(df.get("error", pd.Series(dtype=object)).notna().sum()) if "error" in df else 0
    print("=" * 74)
    print(f"FIELD RELIABILITY ACROSS {n} FILES")
    print("=" * 74)
    print(f"  unreadable                 : {err}")
    for c in ("fir_no", "sections", "report_date", "occur_date", "km_from_ps"):
        if c in df:
            print(f"  {c:<27}: {df[c].notna().mean():6.1%} filled")
    print(f"  {'vehicles named':<27}: {(df.n_vehicles > 0).mean():6.1%}")
    print(f"  {'Kannada text present':<27}: {(df.kannada_chars > 200).mean():6.1%}")

    print("\n  severity labels, from the legal sections:")
    for lab, col in (("fatal (304A)", "fatal"), ("grievous (338)", "grievous"),
                     ("hurt (337)", "hurt"), ("rash driving (279)", "rash")):
        if col in df:
            print(f"     {lab:<22} {int(df[col].sum()):>4}  ({df[col].mean():.0%})")

    labelled = df[(df.rash == 1) | (df.hurt == 1) | (df.fatal == 1)]
    print(f"\n  usable road-accident records: {len(labelled)}")
    print(f"  (the Delhi set, for comparison: 154)")

    print("\n  by station:")
    for st, g in df.groupby("station"):
        print(f"     {st:<34} {len(g):>4} files, "
              f"{int(((g.rash == 1) | (g.hurt == 1) | (g.fatal == 1)).sum()):>4} labelled")

    print(f"\n  wrote {OUT}")


if __name__ == "__main__":
    main()
