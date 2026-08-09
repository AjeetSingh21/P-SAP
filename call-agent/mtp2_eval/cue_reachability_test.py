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
    print("  3. a script with no cue vocabulary returns None, not False")
    print("=" * 78)
    # Kannada for "a man is injured". Until Kannada cues exist, _injured must report that
    # it CANNOT TELL — returning False here is what would withhold an ambulance from every
    # Kannada accident, which is c6940c2 in a third language.
    kannada_injury = "ವ್ಯಕ್ತಿ ಗಾಯಗೊಂಡಿದ್ದಾರೆ"
    got = e._injured(f"caller: {kannada_injury}")
    ok = got is None
    if not ok:
        fails.append(f"Kannada text returned {got!r}; expected None (no cue vocabulary)")
    print(f"  {'PASS' if ok else 'FAIL'}  kannada -> {got!r}")

    english_clear = "caller: nobody is hurt, everyone is fine"
    got_en = e._injured(english_clear)
    ok_en = got_en is False
    if not ok_en:
        fails.append(f"English 'nobody is hurt' returned {got_en!r}; expected False")
    print(f"  {'PASS' if ok_en else 'FAIL'}  english no-injury -> {got_en!r}")

    # Pure Tamil -- a script with no cue vocabulary and NOT named in _SCRIPT_RANGES at
    # all. _unreadable_scripts must still flag it (via the "other" bucket), not silently
    # read it as latin because ch.isascii() is False for every character in it.
    tamil_injury = "காயமடைந்தனர்"
    got_ta = e._injured(f"caller: {tamil_injury}")
    ok_ta = got_ta is None
    if not ok_ta:
        fails.append(f"Tamil text returned {got_ta!r}; expected None (no cue vocabulary)")
    print(f"  {'PASS' if ok_ta else 'FAIL'}  tamil -> {got_ta!r}")

    # Code-switch: mostly Latin filler ("sir please come fast to MG Road") plus a Kannada
    # injury clause. A DOMINANT-script test reads this as English, finds no cue, and
    # reports False -- that we read it and nobody is hurt. We did not read the Kannada
    # clause at all, so this must be None, not False.
    code_switch = "sir please come fast to MG Road " + kannada_injury
    got_cs = e._injured(f"caller: {code_switch}")
    ok_cs = got_cs is None
    if not ok_cs:
        fails.append(f"Kannada/English code-switch returned {got_cs!r}; expected None "
                      f"(Latin filler must not mask an unreadable-script injury clause)")
    print(f"  {'PASS' if ok_cs else 'FAIL'}  kannada+english code-switch -> {got_cs!r}")

    # Regression guards: the fix must not make readable scripts return None.
    english_injury = "caller: he is bleeding"
    got_hurt = e._injured(english_injury)
    ok_hurt = got_hurt is True
    if not ok_hurt:
        fails.append(f"English 'he is bleeding' returned {got_hurt!r}; expected True")
    print(f"  {'PASS' if ok_hurt else 'FAIL'}  english injury -> {got_hurt!r}")

    print("\n" + "=" * 78)
    print("  4. SILENCE IS NOT A DENIAL — cue absence must return None, never False")
    print("=" * 78)
    # The cue table is not, and can never be, a complete inventory of the ways a caller can
    # say somebody is dying. Every entry below is a real English description of a person in
    # mortal danger that `_INJURY_CUES` has NO word for. Under the first tri-state they all
    # returned False -- "we read the text and nobody is hurt" -- and once the dispatch gate
    # began reading that value, each one was a withheld ambulance.
    #
    # The first of these is not hypothetical: `stress_test.py` caught it on 9 August 2026
    # and it is why this check exists. Do NOT fix a failure here by adding the missing word
    # to _INJURY_CUES. That turns this check green and leaves the defect: the next missing
    # word is the next withheld ambulance. `_injured` must return None whenever no cue
    # fired, whatever the vocabulary happens to contain on any given day.
    NO_VOCABULARY = [
        "someone is trapped and dying",
        "a man is trapped inside",
        "he is not moving at all",
        "my father is drowning",
        "the child is choking",
        "they are buried under the rubble",
        "the driver was crushed",
    ]
    for phrase in NO_VOCABULARY:
        got_s = e._injured(f"caller: {phrase}")
        # True is fine -- a cue happening to cover it is a bonus. False is the failure.
        ok_s = got_s is not False
        if not ok_s:
            fails.append(f"silence read as denial: {phrase!r} -> False. No cue matched, and "
                         f"'no cue matched' is not 'nobody is hurt'.")
        print(f"  {'PASS' if ok_s else 'FAIL'}  {phrase:38} -> {got_s!r}")

    # And the converse, so the narrowing did not simply disable withholding altogether:
    # an explicit denial must still read as False, or the stand-down gate can never fire.
    DENIALS = [
        ("caller: nobody is hurt, everyone is fine", False),
        ("caller: koi ghayal nahi hai", False),
    ]
    for phrase, want in DENIALS:
        got_d = e._injured(phrase)
        ok_d = got_d is want
        if not ok_d:
            fails.append(f"explicit denial {phrase!r} returned {got_d!r}; expected {want!r} "
                         f"— without this the system can never stand down")
        print(f"  {'PASS' if ok_d else 'FAIL'}  {phrase:38} -> {got_d!r}")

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
