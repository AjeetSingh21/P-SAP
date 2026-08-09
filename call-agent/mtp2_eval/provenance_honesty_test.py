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
    u = dp.units_for("accident", "critical", 4)
    why = u["why"]["ambulance"]
    bad = [c for c in FALSE_CLAIMS if c in why.lower()]
    ok = not bad
    if not ok:
        fails.append(f"ambulance provenance claims {bad} but "
                     f"{LEARNED_AMBULANCE.name} exists: {why!r}")
    print(f"  {'PASS' if ok else 'FAIL'}  {why}")

    print("\n" + "=" * 78)
    print("  3. it says WHY the learned number was not adopted")
    print("=" * 78)
    # The reason is the whole point. Without it this is just a different opaque string.
    for token in ("not adopted", "scarcity"):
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
    print("  5. the COUNT is unchanged — this test changes wording, not dispatch")
    print("=" * 78)
    # If a later edit wires the learned table in, these drop to 1 and this test must be
    # rewritten by a human who has read the findings document. It must not drift silently.
    for itype, sev, victims, want in (("accident", "critical", 4, 3),
                                      ("accident", "high", 1, 1),
                                      ("medical", "high", 2, 1)):
        got = dp.units_for(itype, sev, victims)["ambulance"]
        ok_n = got == want
        if not ok_n:
            fails.append(f"ambulance count for {itype}/{sev}/{victims} is {got}, was {want}. "
                         f"If the learned policy was adopted, that is a HUMAN decision — see "
                         f"docs/analysis-2026-07/AMBULANCE_2018_FINDINGS.md before changing "
                         f"this expectation.")
        print(f"  {'PASS' if ok_n else 'FAIL'}  {itype}/{sev}/{victims} victims -> {got}")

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
