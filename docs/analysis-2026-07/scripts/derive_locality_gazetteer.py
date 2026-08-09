"""Which Delhi place names does a caller actually say, and which station serves them?

WHY THIS EXISTS
---------------
`match_zone` matches the caller's location against `zones.csv`, which holds 174 Delhi POLICE
STATION names. Callers do not say police station names. They say Nehru Place, Chandni Chowk,
ITO, Sarojini Nagar. Some of those happen to also be station names and match; most do not,
and for those THERE IS NO CORRECT ANSWER IN THE TABLE — the fuzzy matcher picks the
closest-sounding station and reports it. Measured on the live console, 9 August 2026:

    "Nehru Place"    -> SHASTRI PARK METRO STATION   (not confident)
    "Chandni Chowk"  -> CHANDANI MAHAL               (confident)
    "ITO bridge"     -> JANAK PURI                   (not confident)

No confidence threshold fixes this. The name is simply absent.

WHY DERIVE RATHER THAN WRITE THE LIST BY HAND
---------------------------------------------
A hand-written locality->station map is a guess about Delhi's policing geography, and a
wrong entry sends an ambulance to the wrong district while looking authoritative. The real
dispatch logs already contain the answer: `incident_addr` is the free-text address a Delhi
call-taker typed, and `ps_name` is the station that actually handled it. Every row is a
mapping a real dispatcher already made.

WHAT THIS DOES NOT CLAIM
------------------------
Only 11,263 of jan2019's 138,597 rows carry both fields; the rest are blank. So this
gazetteer covers the localities that appear OFTEN in a limited sample, not all of Delhi. It
is a floor under the fuzzy matcher, not a substitute for it, and coverage is reported rather
than assumed.

PRIVACY
-------
`incident_addr` is an incident location, not a person's home, and `Name`/`CLI` are not read
by this script. Only n-grams appearing at least MIN_COUNT times survive, so no individual
address can reach the output. The output file contains place names and station names, no
rows, and no personal data.

    python docs/analysis-2026-07/scripts/derive_locality_gazetteer.py
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
DATASETS = ROOT / "datasets"
ZONES = ROOT / "coverage-optimizer" / "build" / "zones.csv"
OUT = ROOT / "call-agent" / "frontend" / "locality_gazetteer.json"

SOURCES = [
    ("jan2019.xlsx", "Sheet1"),
    ("2018.xlsx", "all2018"),
]

# A phrase must appear this often before it is a locality rather than one incident, and the
# station that handled it must be this dominant before the mapping is trusted. Both are
# safety knobs: a thin or ambiguous entry sends an ambulance to the wrong district.
MIN_COUNT = 12
MIN_SHARE = 0.60
TRAIN_FRAC = 0.7

# Words that carry no location. Hinglish directional filler is most of these addresses --
# "KE PAS" (near), "KE SAMNE" (opposite), "K GATE" -- and an n-gram built from them maps to
# whichever station happens to be common, which is a confident wrong answer.
STOP = {
    "KE", "K", "KI", "KA", "PAS", "PASS", "SAMNE", "SAMNA", "NEAR", "OPP", "OPPOSITE",
    "GATE", "NO", "SE", "PAHLE", "TRAF", "TARAF", "MAIN", "ROAD", "MARG", "GALI", "STREET",
    "BLOCK", "SEC", "SECTOR", "PLOT", "HOUSE", "FLAT", "COLONY", "VILL", "VILLAGE", "AREA",
    "NAGAR", "PURI", "PUR", "GARDEN", "PARK", "CHOWK", "CHOK", "MANDI", "METRO", "STATION",
    # GENERIC PLACE SUFFIXES. Delhi has a Nehru Place, a Connaught Place and a Kalkaji
    # Place; "PLACE" on its own identifies none of them, and as a single-word key it
    # resolved "Nehru Place" to CONNAUGHT PLACE. Same for PURAM (R.K.Puram, Keshav Puram,
    # Shakur Puram) and VIHAR (Mayur Vihar, Sarita Vihar, Metro Vihar). These survive only
    # inside a two-word phrase, where the distinctive half is present to carry them.
    "PLACE", "PURAM", "VIHAR", "BAGH", "KUNJ", "ENCLAVE", "EXTN", "EXTENSION", "PHASE",
    "CAMP", "APARTMENT", "APARTMENTS", "APPTS", "FLOOR", "SIDE", "BACK", "FRONT",
    "SDTASION", "HOSPITAL", "SCHOOL", "COLLEGE", "COLLES", "MARKET", "CROSING", "CROSSING",
    "UNDER", "PAS.", "AND", "THE", "AT", "IN", "ON", "OF", "NA", "NAN", "",
}

TOKEN = re.compile(r"[A-Z]+")


def phrases(addr: str) -> set[str]:
    """One- and two-word candidate place names from an address.

    Two-word phrases matter more than single words: "NEHRU" alone is ambiguous, "NEHRU
    PLACE" is not. Single words are kept only when they are not generic, because "NAGAR"
    on its own is half the place names in Delhi.
    """
    toks = [t for t in TOKEN.findall(addr.upper()) if len(t) > 2]
    out: set[str] = set()
    for i, t in enumerate(toks):
        if t not in STOP:
            out.add(t)
        if i + 1 < len(toks):
            pair = f"{t} {toks[i + 1]}"
            # A pair is useful even when one half is generic -- "NEHRU PLACE", "SAROJINI
            # NAGAR" -- but not when BOTH halves are.
            if t not in STOP or toks[i + 1] not in STOP:
                out.add(pair)
    return out


def load() -> pd.DataFrame:
    frames = []
    for name, sheet in SOURCES:
        p = DATASETS / name
        if not p.exists():
            print(f"  {name}: not found, skipped")
            continue
        try:
            df = pd.read_excel(p, sheet_name=sheet, usecols=["incident_addr", "ps_name"])
        except Exception as exc:                          # noqa: BLE001
            print(f"  {name}: unreadable ({type(exc).__name__}: {exc}), skipped")
            continue
        df = df.dropna(subset=["incident_addr", "ps_name"])
        df["src"] = name
        print(f"  {name}: {len(df):,} rows with both an address and a station")
        frames.append(df)
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def main() -> int:
    zones = pd.read_csv(ZONES)
    zname = {str(s).upper().strip(): int(i)
             for i, s in zip(zones["zone_id"], zones["station_name"])}
    print(f"  zones in build: {len(zname)}")

    df = load()
    if df.empty:
        print("  no usable rows in any source")
        return 2

    df["ps"] = df["ps_name"].astype(str).str.upper().str.strip()
    known = df["ps"].isin(zname)
    print(f"\n  rows whose station is one of the 174 zones: {known.sum():,} / {len(df):,}")
    unknown_ps = sorted(set(df.loc[~known, "ps"]))
    if unknown_ps:
        print(f"  stations NOT in zones.csv ({len(unknown_ps)}): {', '.join(unknown_ps[:12])}"
              f"{' ...' if len(unknown_ps) > 12 else ''}")
        print("  ^ these are real Delhi stations the coverage build does not model. Any "
              "address in them cannot resolve correctly and is out of this script's reach.")
    df = df[known].reset_index(drop=True)
    if df.empty:
        print("  nothing usable after restricting to modelled zones")
        return 2

    cut = int(len(df) * TRAIN_FRAC)
    train, test = df.iloc[:cut], df.iloc[cut:]
    print(f"  train {len(train):,} / held-out {len(test):,}")

    counts: dict[str, Counter] = defaultdict(Counter)
    for addr, ps in zip(train["incident_addr"].astype(str), train["ps"]):
        for ph in phrases(addr):
            counts[ph][ps] += 1

    gaz: dict[str, dict] = {}
    for ph, c in counts.items():
        total = sum(c.values())
        if total < MIN_COUNT:
            continue
        station, n = c.most_common(1)[0]
        share = n / total
        if share < MIN_SHARE:
            continue
        gaz[ph] = {"zone_id": zname[station], "station": station,
                   "n": int(total), "share": round(share, 3)}

    print(f"\n  gazetteer entries (>= {MIN_COUNT} uses, >= {MIN_SHARE:.0%} agreement): "
          f"{len(gaz):,}")

    # Held-out accuracy: for each unseen address, does the gazetteer's best phrase point at
    # the station that actually handled it? Coverage and accuracy are reported separately --
    # a gazetteer that answers rarely but correctly is useful; one that answers often and
    # wrongly is worse than nothing.
    hit = miss = uncovered = 0
    for addr, ps in zip(test["incident_addr"].astype(str), test["ps"]):
        best = None
        for ph in phrases(addr):
            e = gaz.get(ph)
            if e and (best is None or e["n"] > best["n"]):
                best = e
        if best is None:
            uncovered += 1
        elif best["station"] == ps:
            hit += 1
        else:
            miss += 1
    answered = hit + miss
    print(f"  held-out coverage : {answered}/{len(test)} ({answered / max(1, len(test)):.0%}) "
          f"addresses matched at least one entry")
    print(f"  held-out accuracy : {hit}/{answered} ({hit / max(1, answered):.0%}) "
          f"of those point at the station that really handled it")
    print(f"  not covered       : {uncovered}")

    print("\n  most-used entries:")
    for ph, e in sorted(gaz.items(), key=lambda kv: -kv[1]["n"])[:18]:
        print(f"    {ph:26} -> {e['station']:22} n={e['n']:<5} share={e['share']:.2f}")

    OUT.write_text(json.dumps(
        {"_source": "derived from incident_addr/ps_name in " +
                    ", ".join(n for n, _ in SOURCES),
         "_min_count": MIN_COUNT, "_min_share": MIN_SHARE,
         "_heldout_coverage": round(answered / max(1, len(test)), 4),
         "_heldout_accuracy": round(hit / max(1, answered), 4),
         "entries": gaz}, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"\n  written -> {OUT}")
    print("  Nothing is wired in by this script. Adopting it is a separate, reviewed step.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
