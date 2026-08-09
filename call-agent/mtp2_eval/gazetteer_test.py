"""Callers say Delhi place names. The zone table holds police station names.

WHY THIS EXISTS
---------------
`match_zone` matches the caller's location against the 174 POLICE STATION names in
`zones.csv`. Callers do not say police station names — they say Nehru Place, Chandni Chowk,
ITO. For those there is NO correct answer in the table, so the fuzzy matcher returns the
closest-sounding station and the ambulance goes there.

Measured on 1,500 held-out real Delhi dispatch addresses, 9 August 2026:

    today's matcher   overall accuracy            33%
                      says "confident" on         57% of addresses
                      accuracy WHEN confident     54%   <-- wrong half the time it is sure

That last line is the one that matters. `zone_match_test.py` exists because "a match that is
wrong AND confident is the worst output this system can produce", and by that standard the
matcher is producing its worst output on half of all confident answers.

THE GAZETTEER, AND WHY IT DOES NOT SIMPLY REPLACE THE MATCHER
--------------------------------------------------------------
`locality_gazetteer.json` is derived from `incident_addr`/`ps_name` in the real dispatch
logs — the address a Delhi call-taker typed, and the station that actually handled it. On
the same held-out addresses it answers 60% of the time at 74% accuracy, against the fuzzy
matcher's 45% on those same rows.

74% is better and it is still not certainty. So the gazetteer is calibrated rather than
trusted, and the agreement share of each entry is what calibrates it:

    share 0.60-0.70   62% accurate
    share 0.70-0.80   74% accurate
    share 0.80-0.90   83% accurate
    share >= 0.90     87% accurate

Monotonic, so the share is a real confidence signal. Nothing reaches 95%, so NO gazetteer
answer may be confident on its own merit — but gating confidence at share >= 0.80 gives 83%
where today gives 54%. Below that the zone is still used, and the operator is asked.

    call-agent\\.venv\\Scripts\\python.exe call-agent\\mtp2_eval\\gazetteer_test.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "frontend"))

import fleet_dispatcher as fleet  # noqa: E402

# Localities a caller would really name that are NOT police station names. Before the
# gazetteer these could only ever resolve to whichever station sounded closest.
NOT_STATION_NAMES = ["nehru place", "chandni chowk", "connaught place"]

CONFIDENT_AT = 0.80          # the calibrated bar, from the table in this docstring


def main() -> int:
    fails: list[str] = []
    ready, msg = fleet.check_requirements()
    if not ready:
        print(f"  cannot run: {msg}")
        return 2
    fd = fleet.get_dispatcher()

    print("=" * 78)
    print("  1. the gazetteer is loaded and carries its provenance")
    print("=" * 78)
    gaz = getattr(fd, "gazetteer", None)
    ok = isinstance(gaz, dict) and len(gaz) > 100
    if not ok:
        fails.append(f"no gazetteer loaded: {type(gaz).__name__}, "
                     f"{len(gaz) if isinstance(gaz, dict) else 'n/a'} entries")
    print(f"  {'PASS' if ok else 'FAIL'}  {len(gaz) if isinstance(gaz, dict) else 0} entries")

    print("\n" + "=" * 78)
    print("  2. a locality that is not a station name still resolves")
    print("=" * 78)
    for loc in NOT_STATION_NAMES:
        ms = fd.match_zone(loc, top_k=1)
        got = ms[0] if ms else None
        # The assertion is that SOMETHING comes back, not that a particular zone does —
        # this test cannot know Delhi's policing geography and must not pretend to.
        ok_l = got is not None
        if not ok_l:
            fails.append(f"{loc!r} matched no zone at all")
        print(f"  {'PASS' if ok_l else 'FAIL'}  {loc:20} -> "
              f"{getattr(got, 'name', None)!r} score={getattr(got, 'score', None)} "
              f"confident={getattr(got, 'confident', None)}")

    print("\n" + "=" * 78)
    print("  3. a WEAK gazetteer entry is never reported as confident")
    print("=" * 78)
    # The safety property. A 62%-accurate answer presented as certain is the failure
    # `zone_match_test` was written for, arriving by a new route.
    #
    # ONLY WHERE THE GAZETTEER IS THE SOLE EVIDENCE. Many gazetteer keys are also station
    # names — MAYUR VIHAR has share 0.715 and is a zone in its own right — and there the
    # fuzzy matcher agrees independently. Two methods agreeing is stronger evidence than
    # either alone, so confident is CORRECT in that case and pinning it down would refuse a
    # right answer. The first version of this check asserted otherwise and was wrong; the
    # property is about disagreement, where the gazetteer overrides fuzzy on its own say-so.
    weak = [k for k, v in (gaz or {}).items() if v.get("share", 0) < CONFIDENT_AT]
    strong = [k for k, v in (gaz or {}).items() if v.get("share", 0) >= CONFIDENT_AT]
    print(f"  {len(weak)} entries below share {CONFIDENT_AT}, {len(strong)} at or above")
    checked = agreed = 0
    for key in weak:
        ms = fd.match_zone(key, top_k=1)
        if not ms:
            continue
        entry_zone = gaz[key]["zone_id"]
        if ms[0].zone_id != entry_zone:
            continue                       # gazetteer did not win here; nothing to check
        fz = fd._fuzzy_match(key, top_k=1)
        if fz and fz[0].zone_id == entry_zone:
            agreed += 1
            continue                       # independent agreement — confidence is earned
        checked += 1
        if ms[0].confident:
            fails.append(f"weak entry {key!r} (share {gaz[key]['share']}) came back "
                         f"CONFIDENT on the gazetteer's word alone")
        if checked >= 60:
            break
    print(f"  {'PASS' if not fails else 'FAIL'}  {checked} gazetteer-only weak matches "
          f"checked, none confident ({agreed} agreed with fuzzy and kept confidence)")

    print("\n" + "=" * 78)
    print("  4. an exact station name is unaffected")
    print("=" * 78)
    # The gazetteer must not degrade the cases that already worked.
    for name in ("SAROJINI NAGAR", "SAKET", "NARELA"):
        ms = fd.match_zone(name, top_k=1)
        got = ms[0] if ms else None
        ok_n = got is not None and str(got.name).upper().strip() == name and got.confident
        if not ok_n:
            fails.append(f"{name!r} -> {getattr(got, 'name', None)!r} "
                         f"confident={getattr(got, 'confident', None)}; expected itself, confident")
        print(f"  {'PASS' if ok_n else 'FAIL'}  {name:18} -> {getattr(got, 'name', None)!r} "
              f"confident={getattr(got, 'confident', None)}")

    print("\n" + "=" * 78)
    if fails:
        print(f"  {len(fails)} FAILURE(S)")
        for f in fails[:20]:
            print(f"    - {f}")
        return 1
    print("  Localities resolve, and a weak match never claims to be sure.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
