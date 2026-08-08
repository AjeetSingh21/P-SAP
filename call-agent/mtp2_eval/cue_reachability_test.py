"""Every injury cue must be able to fire, and every script in the table must have boundaries.

WHY THIS EXISTS
---------------
Three times in this repository a cue has been added that could never match:

  * `\\bनहीं\\b` never matched anything. "नहीं" ends in the anusvara ं (U+0902), category Mn,
    which is not alphanumeric, so there is no word boundary between it and the following
    space. HINDI NEGATION HAD NEVER WORKED, and every romanised negation in the list did,
    so the list looked complete.
  * `question_planner` had the identical bug on "दो" — a spoken "two" thrown away.
  * The Kannada block is absent from _WORD_L/_WORD_R, so for Kannada text every character
    reads as a non-word character and the boundary is vacuous.

A cue that cannot match itself is dead code that looks like coverage. This test makes that
impossible to reintroduce: it asserts the end-to-end property that a sentence containing an
injury cue is read as an injury.

    call-agent\\.venv\\Scripts\\python.exe call-agent\\mtp2_eval\\cue_reachability_test.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "frontend"))

import extract_v2 as e  # noqa: E402

# Scripts the boundary class must name, each with a negation AND a neighbouring letter of
# the SAME script to bury it in.
#
# The neighbour must match the script under test. Surrounding a Kannada negation with ASCII
# "x"/"y" passes whether or not the class covers Kannada -- the ASCII letters are in the
# class and stop the match by themselves, giving a test that is green before AND after the
# fix. The leak only shows when the neighbours are characters the class omits, which is
# exactly what a real Kannada FIR is made of. Verified before this plan was written: with
# Kannada neighbours _negation_present returns True (the negation matches inside a word)
# until the class is extended; with Devanagari neighbours it already returns False.
REQUIRED_IN_BOUNDARY = {
    "devanagari": ("नहीं", "द"),   # nahi, neighbour da
    "kannada": ("ಇಲ್ಲ", "ಗ"),      # illa ("not"), neighbour ka
}


def main() -> int:
    fails: list[str] = []

    print("=" * 78)
    print("  1. every injury cue, placed in a sentence, is read as an injury")
    print("=" * 78)
    dead = 0
    for cue in e._INJURY_CUES:
        got = e._injured(f"caller: {cue} ")
        if got is not True:
            dead += 1
            fails.append(f"cue never fires: {cue!r} -> _injured returned {got!r}")
    print(f"  {'PASS' if dead == 0 else 'FAIL'}  {len(e._INJURY_CUES)} cues checked, "
          f"{dead} could not fire")

    print("\n" + "=" * 78)
    print("  2. the negation boundary class names every script the cues use")
    print("=" * 78)
    for script, (neg, neighbour) in REQUIRED_IN_BOUNDARY.items():
        # A boundary class that omits this script treats its letters as non-word
        # characters, so the negation matches inside an unrelated word. The neighbours
        # must be of that same script -- see the note on REQUIRED_IN_BOUNDARY.
        inside_a_word = neighbour + neg + neighbour
        leaks = e._negation_present(neg, inside_a_word)
        ok = not leaks
        if not ok:
            fails.append(f"{script}: negation {neg!r} matched inside {inside_a_word!r} — "
                         f"the boundary class does not cover this script")
        print(f"  {'PASS' if ok else 'FAIL'}  {script:12} negation is word-anchored")

    print("\n" + "=" * 78)
    if fails:
        print(f"  {len(fails)} FAILURE(S)")
        for f in fails[:20]:
            print(f"    - {f}")
        return 1
    print("  All cue-reachability checks pass.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
