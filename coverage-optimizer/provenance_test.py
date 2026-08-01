"""Eight checks on the provenance guard. No test framework — prints a verdict.

    python coverage-optimizer/provenance_test.py

Runs entirely on temporary files, so it can never touch build/.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import provenance as P


def scenario(root: Path) -> Path:
    """A results file with one input and one output, freshly stamped."""
    (root / "input.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    (root / "matrix.npy").write_text("pretend-binary", encoding="utf-8")
    results = root / "results.json"
    results.write_text(json.dumps({"answer": 42}), encoding="utf-8")
    P.attach(results, "stepX", [root / "input.csv"], [root / "matrix.npy"], root)
    return results


def main() -> None:
    checks: list[tuple[str, bool, str]] = []

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)

        # 1 — a fresh stamp reads CURRENT
        r = scenario(root)
        v = P.verify(r, root)
        checks.append(("fresh stamp reads CURRENT",
                       v["verdict"] == P.CURRENT, v["verdict"]))

        # 2 — changed input contents read STALE, and name the file
        (root / "input.csv").write_text("a,b\n9,9\n", encoding="utf-8")
        v = P.verify(r, root)
        ok = v["verdict"] == P.STALE and any("input.csv" in s for s in v["reasons"])
        checks.append(("changed input reads STALE and names it",
                       ok, f'{v["verdict"]} {v["reasons"]}'))

        # 3 — a deleted input reads MISSING_INPUT
        (root / "input.csv").unlink()
        v = P.verify(r, root)
        checks.append(("deleted input reads MISSING_INPUT",
                       v["verdict"] == P.MISSING_INPUT, v["verdict"]))

        # 4 — a results file with no block reads UNSTAMPED
        bare = root / "bare.json"
        bare.write_text(json.dumps({"answer": 1}), encoding="utf-8")
        v = P.verify(bare, root)
        checks.append(("no block reads UNSTAMPED",
                       v["verdict"] == P.UNSTAMPED, v["verdict"]))

        # 5 — a deleted OUTPUT is reported, not silently passed
        r = scenario(root)
        (root / "matrix.npy").unlink()
        v = P.verify(r, root)
        ok = v["verdict"] == P.STALE and any("matrix.npy" in s for s in v["reasons"])
        checks.append(("deleted output is reported",
                       ok, f'{v["verdict"]} {v["reasons"]}'))

        # 6 — THE CASE THAT PROVES THE DESIGN.
        # Move the input's timestamp without changing a byte of it. A date-based
        # guard calls this STALE and cries wolf; a fingerprint guard calls it
        # CURRENT. Comparing dates is exactly what hid the two build generations.
        r = scenario(root)
        later = time.time() + 120
        os.utime(root / "input.csv", (later, later))
        v = P.verify(r, root)
        checks.append(("touched-but-unchanged input stays CURRENT",
                       v["verdict"] == P.CURRENT, v["verdict"]))

        # 7 — a missing input outranks a missing output.
        # Delete BOTH the recorded input and the recorded output. If the output
        # check ran first (or the two were merged without precedence), this
        # would read STALE instead of MISSING_INPUT.
        r = scenario(root)
        (root / "input.csv").unlink()
        (root / "matrix.npy").unlink()
        v = P.verify(r, root)
        checks.append(("missing input outranks missing output",
                       v["verdict"] == P.MISSING_INPUT, v["verdict"]))

        # 8 — a changed input outranks a missing output.
        # Change the input's contents AND delete the output. Verdict must be
        # STALE, and the reasons must name only the input, never the output —
        # that is what pins the ordering rather than merely the verdict, since
        # a merged/reversed check could still land on STALE by way of the
        # output while wrongly citing "matrix.npy" instead of "input.csv".
        r = scenario(root)
        (root / "input.csv").write_text("a,b\n9,9\n", encoding="utf-8")
        (root / "matrix.npy").unlink()
        v = P.verify(r, root)
        ok = (v["verdict"] == P.STALE
              and any("input.csv" in s for s in v["reasons"])
              and not any("matrix.npy" in s for s in v["reasons"]))
        checks.append(("changed input outranks missing output",
                       ok, f'{v["verdict"]} {v["reasons"]}'))

    print("provenance guard\n")
    passed = 0
    for name, ok, detail in checks:
        passed += ok
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}"
              + ("" if ok else f"   -> got {detail}"))
    print(f"\n  {passed}/{len(checks)} PASS")
    sys.exit(0 if passed == len(checks) else 1)


if __name__ == "__main__":
    main()
