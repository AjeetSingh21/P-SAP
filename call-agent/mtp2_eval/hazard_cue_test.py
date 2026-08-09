"""A hazard the caller names and the system does not record is a fire engine that never rolls.

WHY THIS EXISTS
---------------
Measured on a spoken Delhi call, 9 August 2026:

    caller : "There is a strong smell of gas in the market at Karol Bagh.
              Nobody is hurt but the shopkeepers are all coming outside."
    result : type=medical  hazards=[]  ambulance=1  police=0  fire=0

An ambulance went to a gas leak and nothing went to the gas. The dispatch gate was not at
fault — `fire_triggers` rolls an engine for any hazard containing "gas", and given
`hazards=['gas leak']` it does. The hazard was never recorded, because `_HAZARD_CUES` held
"gas smell" and the caller said "smell of gas". One word order was covered and the other
was not.

Probing the rest of the table found the same shape in nine more places, and the worst of
them is not gas:

    "the building has collapsed"          -> no collapse hazard   (cue: "building collapse")
    "the building is burning"             -> no fire hazard       (cue: "on fire", "flames")
    "someone is buried under the rubble"  -> no trapped hazard    (Hindi "मलबा" only)
    "the roof has come down"              -> no collapse hazard   (cue: "roof fell")

THE CLASS OF DEFECT, AND WHY IT IS NOT THE INJURY ONE
------------------------------------------------------
The cue tables are written in one grammatical form and callers use another — noun where the
table has a verb, present where it has past, a synonym the writer did not think of. This
file already documents the fix for Hindi: "Stems only, no inflected endings... the anchor is
at the START, so 'फंस' reaches 'फंसे', 'फंसा'". `_starts_word` gives English the same
property for free and the English cues were simply not written to use it. "collaps" reaches
collapse, collapsed and collapsing; "building collapse" reaches one sentence.

This is NOT the `_injured` problem solved on the same day, and the difference decides how
generous to be. There, cue absence was being read as positive evidence that nobody was hurt,
which WITHHELD an ambulance — so the fix was to stop drawing that inference at all. Hazards
never withhold anything: they only ADD an engine, on top of a floor derived from the
incident type. So a missing hazard cue silently under-dispatches and a spurious one costs a
vehicle that gets stood down. The asymmetry is the same one `extract_v2` already states
about a leaking fuel tank — cheaper to stand an engine down than to summon it late — so
generous matching is correct HERE in a way it is not for injury.

Generous is not unbounded. A bare "gas" cue is 3 characters, takes the `_starts_word` path,
and that anchors the START only: it would match "gasping". "He is gasping for air" would put
a fire engine on a respiratory emergency, which is the `gun`/"begun" collision this file was
already bitten by. So the cues below are phrases and stems chosen to be unambiguous, not
short words chosen to be broad.

    call-agent\\.venv\\Scripts\\python.exe call-agent\\mtp2_eval\\hazard_cue_test.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "frontend"))

import extract_v2 as e  # noqa: E402

# (hazard the control room should record, what the caller actually says)
#
# These are phrasings, not cues. The test asserts the SYSTEM's behaviour, so a fix must
# widen the vocabulary rather than edit this table to match whatever the code does today.
PHRASINGS = [
    ("gas leak",  "there is a strong smell of gas"),
    ("gas leak",  "i can smell gas"),
    ("gas leak",  "smells like gas in here"),
    ("gas leak",  "the gas is leaking from the cylinder"),
    ("gas leak",  "there is a gas leak"),
    ("smoke",     "there is a lot of smoke"),
    ("smoke",     "i can smell smoke"),
    ("fire",      "the shop is on fire"),
    ("fire",      "there are flames coming out"),
    ("fire",      "the building is burning"),
    ("fuel leak", "petrol is leaking from the tank"),
    ("fuel leak", "there is diesel on the road"),
    ("live wire", "there is a live wire on the road"),
    ("live wire", "the pole is sparking"),
    ("weapon",    "he has a knife"),
    ("weapon",    "the man has a sword"),
    ("collapse",  "the building has collapsed"),
    ("collapse",  "a wall collapsed on them"),
    ("collapse",  "the roof has come down"),
    ("trapped",   "people are trapped inside"),
    ("trapped",   "someone is buried under the rubble"),
    ("crowd",     "a mob is gathering"),
    ("crowd",     "there is a big crowd getting angry"),
]

# Things that must NOT be read as a hazard. Each has a cost: a spurious hazard sends an
# engine that was not needed.
NOT_HAZARDS = [
    # The `gun`/"begun" collision class. A bare "gas" cue would match this.
    ("gas leak",  "he is gasping for air"),
    ("fire",      "there is no fire"),
]

# WE ASK ABOUT HAZARDS BY NAMING THEM, so our own question must never become evidence.
# `question_planner`'s hazard question is quoted verbatim; scanning the raw transcript once
# matched `smoke`, `weapon` and `fuel` in OUR OWN WORDS, and a caller who said "nothing
# dangerous" was recorded as reporting all three. The guard is `_caller_speech`, which drops
# operator-tagged lines, so this must be built as a REAL transcript — labelling the question
# "caller:" tests nothing but the label.
SELF_QUESTION = (
    "Operator: Is there anything dangerous there right now — fire, smoke, a weapon, "
    "leaking fuel?\n"
    "Caller: No, nothing like that.\n"
)

# KNOWN, ACCEPTED OVER-RECORDING — asserted so it stays a decision rather than drifting into
# a surprise. `_NEGATIONS` has no bare "no", and it is shared with `_injured`, where "no, he
# is bleeding" would negate a real injury and withhold an ambulance. Recording a hazard that
# is not there costs an engine that gets stood down. Those costs are not comparable, so the
# looser reading stays on the hazard side. If a future change makes these stop firing,
# CHECK WHAT IT DID TO `_injured` BEFORE CELEBRATING.
ACCEPTED_OVER_RECORDING = [
    ("gas leak", "there is no gas leak"),
    ("weapon",   "nobody has a weapon"),
]

# The vehicle-summoning subset. `rule_based_dispatch` rolls an engine for any hazard whose
# name contains one of these, so a miss in this group is a missing fire engine rather than
# a missing line on a screen.
FIRE_TRIGGERS = ("fire", "gas", "smoke", "explos", "burn", "fuel", "petrol", "diesel")


def main() -> int:
    fails: list[str] = []

    print("=" * 78)
    print("  1. every cue in the table can fire")
    print("=" * 78)
    dead = 0
    total = 0
    for hazard, cues in e._HAZARD_CUES.items():
        for cue in cues:
            total += 1
            if hazard not in e._reported_hazards(f"caller: {cue} "):
                dead += 1
                fails.append(f"dead cue: {cue!r} does not produce {hazard!r}")
    print(f"  {'PASS' if dead == 0 else 'FAIL'}  {total} cues checked, {dead} cannot fire")

    print("\n" + "=" * 78)
    print("  2. realistic phrasings are recorded as the right hazard")
    print("=" * 78)
    missed_engine = 0
    for want, phrase in PHRASINGS:
        got = e._reported_hazards(f"caller: {phrase}")
        ok = want in got
        if not ok:
            fails.append(f"{phrase!r} -> {got!r}, expected {want!r}")
            if any(k in want for k in FIRE_TRIGGERS):
                missed_engine += 1
        print(f"  {'PASS' if ok else 'FAIL'}  {want:<10} <- {phrase!r}")
    if missed_engine:
        print(f"\n  !! {missed_engine} of the misses are FIRE-SUMMONING hazards — each one "
              f"is an engine that does not roll")

    print("\n" + "=" * 78)
    print("  3. and things that are not hazards are not recorded as hazards")
    print("=" * 78)
    for hazard, phrase in NOT_HAZARDS:
        got = e._reported_hazards(f"caller: {phrase}")
        ok = hazard not in got
        if not ok:
            fails.append(f"{phrase!r} was read as {hazard!r}")
        print(f"  {'PASS' if ok else 'FAIL'}  not {hazard:<10} <- {phrase[:52]!r}")

    got_self = e._reported_hazards(SELF_QUESTION)
    ok_self = got_self == []
    if not ok_self:
        fails.append(f"our own hazard question was read as evidence: {got_self!r} — "
                     f"_caller_speech is no longer dropping the operator's line")
    print(f"  {'PASS' if ok_self else 'FAIL'}  our own question is not evidence -> {got_self!r}")

    print("\n" + "=" * 78)
    print("  4. accepted over-recording, asserted so it stays a decision")
    print("=" * 78)
    for hazard, phrase in ACCEPTED_OVER_RECORDING:
        got = e._reported_hazards(f"caller: {phrase}")
        still = hazard in got
        if not still:
            fails.append(f"{phrase!r} no longer records {hazard!r}. That may be an "
                         f"improvement — but if a bare 'no' was added to _NEGATIONS, check "
                         f"what it did to _injured first: 'no, he is bleeding' must NOT "
                         f"read as no injury.")
        print(f"  {'PASS' if still else 'FAIL'}  {hazard:<10} still recorded <- {phrase!r}")

    print("\n" + "=" * 78)
    if fails:
        print(f"  {len(fails)} FAILURE(S)")
        for f in fails[:25]:
            print(f"    - {f}")
        return 1
    print(f"  All {len(PHRASINGS)} phrasings recorded, {len(NOT_HAZARDS)} non-hazards rejected.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
