"""When the console explains a number, the explanation has to be true.

WHY THIS EXISTS
---------------
`units_for` returns a `why` string per vehicle so a dispatcher can be asked "why three
ambulances?" and have an answer that survives an inquiry. For the ambulance count that
answer was, verbatim:

    "conservative default (the learned log has no data on this vehicle)"

That is false. `datasets/ambulance-2018.xlsx` arrived on 7 August 2026 — 205,458 Delhi CATS
rows over 199,391 incidents — and the policy WAS learned from it:
`training-kit/build/dispatch_policy_ambulance_p90.json`, 59,241 incidents mapped onto the
four-type taxonomy, at p90, under-dispatch 2.12%. Every learned cell is 1.

It was not put live, and that was a deliberate human decision recorded in
`docs/analysis-2026-07/AMBULANCE_2018_FINDINGS.md`: CATS may have sent one ambulance because
one was FREE, not because one sufficed, and the dataset cannot separate fleet scarcity from
clinical need. So the conservative count stays.

"No data exists" and "the data exists, says 1, and we chose not to trust it" are completely
different statements to put in front of an operator, and only the second is true. The first
also invites the next reader to go looking for a dataset that is already in the repository.

This test pins the distinction. It does NOT assert the count — that is a human decision, and
`ambulance=3` for a critical 4-casualty crash is the current one.

    call-agent\\.venv\\Scripts\\python.exe call-agent\\mtp2_eval\\provenance_honesty_test.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "frontend"))

import dispatch_policy as dp  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
LEARNED_AMBULANCE = ROOT / "training-kit" / "build" / "dispatch_policy_ambulance_p90.json"

# Wording that would be false while that file exists.
FALSE_CLAIMS = ("no data on this vehicle", "has no data", "no learned policy")


def main() -> int:
    fails: list[str] = []

    print("=" * 78)
    print("  1. the learned ambulance policy is where the docs say it is")
    print("=" * 78)
    exists = LEARNED_AMBULANCE.exists()
    if not exists:
        # Not a failure of the code — but every claim below depends on it, so say so
        # loudly rather than passing vacuously.
        print(f"  SKIP  {LEARNED_AMBULANCE} is missing; the provenance claims below cannot "
              f"be checked. If the file was deleted on purpose, this test must be revisited.")
        return 2
    print(f"  PASS  {LEARNED_AMBULANCE.name}")

    print("\n" + "=" * 78)
    print("  2. the ambulance provenance does not claim the data is absent")
    print("=" * 78)
    # BELOW the mass-casualty threshold on purpose: this is the branch where the learned
    # table is used, and checks 2, 3 and 6 are about what that branch says. Sampling a
    # 4-casualty call here would test the conservative branch and quietly stop checking
    # the learned provenance at all.
    u = dp.units_for("accident", "critical", 1)
    why = u["why"]["ambulance"]
    bad = [c for c in FALSE_CLAIMS if c in why.lower()]
    ok = not bad
    if not ok:
        fails.append(f"ambulance provenance claims {bad} but "
                     f"{LEARNED_AMBULANCE.name} exists: {why!r}")
    print(f"  {'PASS' if ok else 'FAIL'}  {why}")

    print("\n" + "=" * 78)
    print("  3. the ambulance count now cites the dispatches it came from")
    print("=" * 78)
    # ADOPTED 9 AUGUST 2026, by the project owner, after being shown the counts it would
    # produce and the recorded argument against it. This check was the inverse until then:
    # it asserted the string explained why the learned table was NOT used.
    #
    # The argument against is not refuted by adoption and is worth keeping in front of
    # whoever reads this next: CATS may have sent one ambulance because one was FREE, not
    # because one sufficed, and datasets/ambulance-2018.xlsx cannot tell those apart.
    for token in ("learned", "real dispatches"):
        got = token in why.lower()
        if not got:
            fails.append(f"ambulance provenance does not mention {token!r}: {why!r}")
        print(f"  {'PASS' if got else 'FAIL'}  mentions {token!r}")

    print("\n" + "=" * 78)
    print("  4. the police provenance still says it IS learned")
    print("=" * 78)
    # Guard against fixing the ambulance string by making every string vague.
    pcr_why = u["why"]["pcr"]
    ok_pcr = "learned" in pcr_why.lower()
    if not ok_pcr:
        fails.append(f"pcr provenance no longer says it is learned: {pcr_why!r}")
    print(f"  {'PASS' if ok_pcr else 'FAIL'}  {pcr_why}")

    print("\n" + "=" * 78)
    print("  5. the counts are the ones the CATS data actually recorded")
    print("=" * 78)
    # Every learned cell in the ambulance table is 1 — that is not a bug in this test, it
    # is the finding. 59,241 incidents, p90, and 1.03 vehicles per incident across the
    # whole log. The conservative rule these replace sent 3 to a critical 4-casualty
    # crash and 6 to a ten-casualty one.
    #
    # ABOVE A CASUALTY THRESHOLD THE LEARNED TABLE IS NOT USED, and that is the whole
    # reason this split exists. The CATS log has NO casualty column — every learned cell
    # sits in band "0" — so the table has never distinguished a ten-casualty crash from a
    # single-patient one. Its 1 is well evidenced for ordinary calls and is pure
    # extrapolation above them, on the one kind of incident where being wrong is worst.
    #
    # So: learned below the threshold, conservative at or above it, and never fewer than
    # either. The line is drawn at 4 because `BANDS` already draws it there ("4-9") —
    # reusing the module's own vocabulary rather than inventing a second one.
    for itype, sev, victims, want in (("accident", "high", 1, 1),
                                      ("medical", "high", 2, 1),
                                      ("accident", "critical", 3, 1),
                                      ("accident", "critical", 4, 3),
                                      ("accident", "critical", 10, 6),
                                      ("accident", "high", 6, 3)):
        got = dp.units_for(itype, sev, victims)["ambulance"]
        ok_n = got == want
        if not ok_n:
            fails.append(f"ambulance count for {itype}/{sev}/{victims} is {got}, expected "
                         f"{want} from the learned CATS table. If the table was reverted, "
                         f"that is a HUMAN decision — see "
                         f"docs/analysis-2026-07/AMBULANCE_2018_FINDINGS.md.")
        print(f"  {'PASS' if ok_n else 'FAIL'}  {itype}/{sev}/{victims} victims -> {got}")

    print("\n" + "=" * 78)
    print("  6. CATS's 'emergency' reaches this system's 'critical'")
    print("=" * 78)
    # The two vocabularies differ by one word for the same top tier. Without the alias the
    # most serious calls miss every learned cell and drop silently to the conservative
    # rule — the one case where a quiet fallback matters most, and it would look like the
    # table working.
    crit = dp.units_for("accident", "critical", 1)["why"]["ambulance"]
    ok_a = "emergency" in crit
    if not ok_a:
        fails.append(f"critical did not reach an 'emergency' cell: {crit!r}")
    print(f"  {'PASS' if ok_a else 'FAIL'}  {crit}")

    print("\n" + "=" * 78)
    print("  7. above the threshold, the console SAYS it stopped using the table")
    print("=" * 78)
    # A number that silently changes basis is the thing this whole file exists to prevent.
    # If a dispatcher is sent 6 instead of 1, the reason has to be on the screen.
    mass = dp.units_for("accident", "critical", 10)["why"]["ambulance"]
    for token in ("conservative", "casualty", "not the learned table"):
        got = token in mass.lower()
        if not got:
            fails.append(f"mass-casualty provenance does not mention {token!r}: {mass!r}")
        print(f"  {'PASS' if got else 'FAIL'}  mentions {token!r}")

    print("\n" + "=" * 78)
    if fails:
        print(f"  {len(fails)} FAILURE(S)")
        for f in fails:
            print(f"    - {f}")
        return 1
    print("  The console's explanation of the ambulance count is true.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
