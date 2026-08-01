"""Report whether each result in build/ still matches the inputs that produced it.

    python coverage-optimizer/check_build.py

Exit status is 0 only when every result reads CURRENT, so this can gate a commit
later if that is ever wanted. It reports and stops — it never re-runs a step and
never deletes anything. Deciding what to do about a stale result is a person's
job.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import config as C
import provenance as P

NAME_W = 30


def main() -> None:
    results = sorted(C.BUILD.glob("*.json"))
    if not results:
        sys.exit(f"No results found in {C.BUILD}")

    print(f"provenance of {len(results)} results in {C.BUILD}\n")
    print(f"  {'result':<{NAME_W}}{'step':<10}{'inputs':>8}   verdict")
    print("  " + "-" * (NAME_W + 34))

    bad = 0
    for path in results:
        r = P.verify(path, C.ROOT)
        counts = f'{r["ok"]}/{r["total"]}' if r["total"] else "-"
        line = f'  {r["file"]:<{NAME_W}}{r["step"]:<10}{counts:>8}   {r["verdict"]}'
        if r["reasons"]:
            line += " - " + "; ".join(r["reasons"][:2])
        print(line)
        if r["verdict"] != P.CURRENT:
            bad += 1

    print()
    if bad:
        print(f"  {bad} of {len(results)} results are not CURRENT.")
        print("    UNSTAMPED     - written before the guard existed. Re-run that step.")
        print("    STALE         - an input changed after the result was written.")
        print("    MISSING_INPUT - a file the result depended on is gone.")
        print("  Nothing was re-run and nothing was deleted.")
    else:
        print("  Every result matches the inputs recorded for it.")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
