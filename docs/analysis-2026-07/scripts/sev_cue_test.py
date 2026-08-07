"""Which Hindi death/injury words actually separate FATAL from INJURY-only?

The severity ladder cannot tell a fatal crash from a bruise on real Hindi (2.39 vs 2.32
on a 0-3 scale). The signal IS in the text — 86% of FATAL FIRs say someone died — so the
cues are simply not looking for the words real police reports use.

The existing Devanagari critical cues are conversational: "मर गया", "बेहोश". A police FIR
writes formally: "मृत", "मृत्यु", "शव". Different register, same event.

This does not guess. Each candidate is scored on the 154 real FIRs:
    HIT  = fires on a FATAL report          (want high)
    FALSE= fires on an INJURY-only report   (want ~zero — a false CRITICAL is over-triage,
           the safe direction, but it still destroys the ability to discriminate)
Anything that fires on both is useless, however sensible it looks.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]   # repo root, not a hardcoded drive

sys.path.insert(0, f"{ROOT}/docs/analysis-2026-07/scripts")
import fir_full                                        # noqa: E402

CRITICAL_CANDIDATES = [
    "मृत", "मृतक", "मृत्यु", "मौत", "शव", "दम तोड़", "निधन", "मरा", "मरी",
    "मर गय", "जान गई", "जान चली", "expired", "declared dead", "brought dead",
]
HIGH_CANDIDATES = [
    "गंभीर", "घायल", "चोट", "फ्रैक्चर", "हड्डी", "लहूलुहान", "खून",
    "अस्पताल", "injured", "grievous", "MLC",
]


def main() -> None:
    seen: dict[str, Path] = {}
    for p in Path(f"{ROOT}/datasets/FIR_delhi_north").rglob("*.html"):
        seen.setdefault(p.name, p)
    firs = [fir_full.parse(p) for p in seen.values()]

    fatal = [f for f in firs if f["fatal"]]
    injury = [f for f in firs if not f["fatal"] and (f["hurt"] or f["grievous"])]
    print(f"FATAL reports: {len(fatal)}   INJURY-only reports: {len(injury)}\n")

    def score(cands, label):
        print("=" * 76)
        print(f"{label}   (want: high on FATAL, near-zero on INJURY-only)")
        print("=" * 76)
        print(f"  {'candidate':16} {'FATAL hit':>10} {'INJURY hit':>11}  {'separation':>10}")
        keep = []
        for c in cands:
            fh = sum(c in f["narrative"] for f in fatal) / max(len(fatal), 1)
            ih = sum(c in f["narrative"] for f in injury) / max(len(injury), 1)
            sep = fh - ih
            flag = ""
            if fh >= 0.25 and ih <= 0.20:
                flag = "  <- USE"
                keep.append(c)
            elif ih > 0.30:
                flag = "  (fires on both — useless)"
            print(f"  {c:16} {fh:>9.0%} {ih:>10.0%}  {sep:>+10.0%}{flag}")
        return keep

    keep_c = score(CRITICAL_CANDIDATES, "CRITICAL candidates (death)")
    print()
    keep_h = score(HIGH_CANDIDATES, "HIGH candidates (injury)")

    print("\n" + "=" * 76)
    print("COVERAGE if the kept CRITICAL cues are added")
    print("=" * 76)
    if keep_c:
        cov_f = sum(any(c in f["narrative"] for c in keep_c) for f in fatal) / len(fatal)
        cov_i = sum(any(c in f["narrative"] for c in keep_c) for f in injury) / len(injury)
        print(f"  would mark CRITICAL: {cov_f:.0%} of FATAL   vs   {cov_i:.0%} of INJURY-only")
        print(f"  kept: {keep_c}")
    else:
        print("  nothing survived")

    # collision check, the आग/आगे lesson
    print("\n" + "=" * 76)
    print("COLLISION CHECK — does any kept cue sit inside a longer ordinary word?")
    print("=" * 76)
    allt = " ".join(f["narrative"] for f in firs)
    for c in keep_c + keep_h:
        longer = set()
        for m in re.finditer(re.escape(c), allt):
            j = m.end()
            tail = ""
            while j < len(allt) and not allt[j].isspace() and len(tail) < 6:
                tail += allt[j]
                j += 1
            if tail and re.match(r"^[\u0900-\u097F]", tail):
                longer.add(c + tail)
        sample = sorted(longer)[:5]
        print(f"  {c:16} -> {sample if sample else 'clean'}")


if __name__ == "__main__":
    main()
