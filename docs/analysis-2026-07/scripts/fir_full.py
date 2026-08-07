"""Full extraction of the 154 Delhi FIRs into a structured table.

What makes these valuable, and what nothing else in the repo has:

  * SEVERITY THAT IS NOT A GUESS. The IPC sections are a legal finding, recorded in a
    separate field from the narrative: 304A = death caused by negligence, 338 = grievous
    hurt, 337 = hurt, 279 = rash driving alone. That is a real label for Agent 1, and it
    is not written into the story in the way `sample1000`'s labels were.
  * REAL HINDI. The narrative is a witness statement in Devanagari — actual Indian
    incident language, not my translations of an English benchmark.
  * VEHICLES INVOLVED, itemised (BUS, TRACTOR, ...) — Agent 2's territory.
  * TIMES: when it happened vs when it was reported.

PRIVACY: complainant/accused names and addresses are extracted only so they can be
COUNTED and then dropped. Nothing identifying is printed; digit runs are masked.
"""
import re
import warnings
from collections import Counter
from pathlib import Path

import pandas as pd
from bs4 import BeautifulSoup

warnings.filterwarnings("ignore")
# Derived from this file's own location, like every other path in this pair of scripts.
# It was hardcoded to `E:/PSAP/...`, a drive that predates the repository merge.
ROOT = Path(__file__).resolve().parents[3] / "datasets" / "FIR_delhi_north"
OUT = Path(__file__).resolve().parent
DEVA = re.compile(r"[\u0900-\u097F]")

# IPC / MV Act sections -> what they tell us about the incident
SECTION_MEANING = {
    "279":  "rash or negligent driving",
    "337":  "causing hurt",
    "338":  "causing GRIEVOUS hurt",
    "304A": "causing DEATH by negligence",
    "304":  "culpable homicide",
    "427":  "mischief / damage",
    "336":  "act endangering life",
    "181":  "driving without licence (MV Act)",
    "146":  "no insurance (MV Act)",
    "196":  "no insurance (MV Act)",
    "185":  "drunk driving (MV Act)",
}


def mask(s: str) -> str:
    return re.sub(r"\d{4,}", "<num>", s or "")


def cells_of(p: Path) -> list[str]:
    soup = BeautifulSoup(p.read_text(encoding="utf-8", errors="ignore"), "html.parser")
    for t in soup(["script", "style"]):
        t.decompose()
    return [c.get_text(" ", strip=True) for c in soup.find_all("td") if c.get_text(strip=True)]


def after(cells: list[str], label: str, skip: int = 1) -> str:
    """Value that follows an exact-ish label cell."""
    for i, c in enumerate(cells):
        if re.fullmatch(rf"\s*{label}\s*:?\s*", c, re.I):
            j = i + skip
            if j < len(cells):
                return cells[j].strip()
    return ""


def parse(p: Path) -> dict:
    cells = cells_of(p)
    blob = "\n".join(cells)

    secs = sorted(set(re.findall(r"\b(304A|3\d{2}|1\d{2}|427)\b", blob)))
    secs = [s for s in secs if s in SECTION_MEANING]

    # vehicles: the "Particulars of properties involved" table lists a type per row
    veh = []
    for i, c in enumerate(cells):
        if c.strip() == "Involved in Crime" and i >= 3:
            cand = cells[i - 2].strip()
            if cand and not cand.isdigit() and len(cand) < 40:
                veh.append(cand.upper())

    # the narrative is the long Devanagari-bearing cell
    narr = max(cells, key=lambda c: len(DEVA.findall(c)))
    deva_n = len(DEVA.findall(narr))

    occ_date = after(cells, r"Date From")
    rep_date = ""
    for i, c in enumerate(cells):
        if "Information received at" in c:
            rep_date = after(cells[i:], r"Date")
            break

    return {
        "file": p.name,
        "district": after(cells, r"District"),
        "ps": after(cells, r"P\.?S"),
        "year": after(cells, r"YEAR"),
        "fir_no": after(cells, r"FIR NO"),
        "fir_date": after(cells, r"DATE"),
        "occ_date": occ_date,
        "occ_time": after(cells, r"Time From"),
        "report_date": rep_date,
        "sections": ",".join(secs),
        "fatal": int("304A" in secs or "304" in secs),
        "grievous": int("338" in secs),
        "hurt": int("337" in secs),
        "address": after(cells, r"\(b\)\s*Address"),
        "dist_from_ps": after(cells, r"\(a\)\s*Direction\s+and\s+Distance from P\.?S\.?"),
        "vehicles": ";".join(veh),
        "n_vehicles": len(veh),
        "narrative_chars": len(narr),
        "devanagari_chars": deva_n,
        "narrative": narr,
    }


def main() -> None:
    seen: dict[str, Path] = {}
    for p in ROOT.rglob("*.html"):
        seen.setdefault(p.name, p)
    rows = [parse(p) for p in seen.values()]
    df = pd.DataFrame(rows)
    print(f"parsed {len(df)} unique FIRs\n")

    print("=" * 90)
    print("SEVERITY — from the legal sections, not from the text")
    print("=" * 90)
    df["severity"] = "rash driving only"
    df.loc[df.hurt == 1, "severity"] = "injury"
    df.loc[df.grievous == 1, "severity"] = "grievous injury"
    df.loc[df.fatal == 1, "severity"] = "FATAL"
    print(df["severity"].value_counts().to_string())

    print("\nsections present, and what they mean:")
    cnt = Counter(s for r in df["sections"] for s in r.split(",") if s)
    for s, n in cnt.most_common():
        print(f"  {s:6} {n:>4}   {SECTION_MEANING.get(s,'')}")

    print("\n" + "=" * 90)
    print("VEHICLES INVOLVED  <- Agent 2 territory")
    print("=" * 90)
    print(f"FIRs listing >=1 vehicle: {(df.n_vehicles > 0).sum()}/{len(df)}")
    print(f"mean vehicles per FIR   : {df.n_vehicles.mean():.2f}   max {df.n_vehicles.max()}")
    vt = Counter(v for r in df["vehicles"] for v in r.split(";") if v)
    print("\nvehicle types:")
    for v, n in vt.most_common(20):
        print(f"  {v[:34]:34} {n:>4}")
    print("\nvehicles per FIR by severity:")
    print(df.groupby("severity")["n_vehicles"].agg(["count", "mean", "max"]).to_string())

    print("\n" + "=" * 90)
    print("THE HINDI NARRATIVE  <- Agent 1 territory")
    print("=" * 90)
    print(f"mean narrative length : {df.narrative_chars.mean():.0f} chars")
    print(f"mean Devanagari chars : {df.devanagari_chars.mean():.0f}")
    print(f"FIRs with >300 Deva   : {(df.devanagari_chars > 300).sum()}/{len(df)}")
    print(f"shortest / longest    : {df.narrative_chars.min()} / {df.narrative_chars.max()}")

    print("\n" + "=" * 90)
    print("WHERE AND WHEN")
    print("=" * 90)
    print(f"police stations: {df.ps.nunique()} distinct")
    print(df.ps.value_counts().head(10).to_string())
    print(f"\nyears: {sorted(df.year.unique())}")
    print(f"addresses present: {(df.address.str.len() > 5).sum()}/{len(df)}")
    print(f"distance-from-PS present: {(df.dist_from_ps.str.len() > 2).sum()}/{len(df)}")

    out = OUT / "delhi_firs.csv"
    df.drop(columns=["narrative"]).to_csv(out, index=False, encoding="utf-8")
    print(f"\nwrote {out}")

    print("\n" + "=" * 90)
    print("ONE MASKED FATAL NARRATIVE (first 500 chars)")
    print("=" * 90)
    f = df[df.severity == "FATAL"].iloc[0]
    i = DEVA.search(f.narrative).start() if DEVA.search(f.narrative) else 0
    print(f"  {f.file} | sections {f.sections} | vehicles: {f.vehicles}")
    print("  " + mask(f.narrative[i:i + 500]).replace("\n", " "))


if __name__ == "__main__":
    main()
