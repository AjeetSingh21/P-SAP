"""Gate: a caller's answer to a clarifying question survives being folded into the incident.

WHY THIS IS A GATE AND NOT A NICETY
-----------------------------------
The agent asks "how many people are hurt?" precisely because it does not know. If the
answer is then dropped, the call is worse than one that was never asked: the caller has
been made to state the casualty count, and the dispatcher still under-sends.

That is not hypothetical. Two ways of losing it have already been found and are pinned
here so they cannot come back:

  1. `_parse_victims` refuses to count anybody without a HARM cue in the text, because
     "two people" in a transcript is a count of PEOPLE, not of the wounded. Correct for a
     transcript, wrong for an ANSWER — asked "how many are hurt?", the caller says "two
     people" and the harm is carried by the question. Bare, that parsed to 0.

  2. Folding an answer in without re-running the model reuses the model's ORIGINAL reading,
     whose victim count predates the answer. `_parse_victims` treats a model-supplied
     number as a floor, so a stale 1 capped a stated 2.

Both failures point the same way — DOWNWARD — and an under-counted casualty under-sends
ambulances. So the assertions below are one-sided: the folded count must be at least what
the caller said. Over-counting is checked only where the caller explicitly denied injury,
which is the one case allowed to lower it.

Needs no model and no network. Runs in milliseconds.

Run:  call-agent\\.venv\\Scripts\\python.exe call-agent\\mtp2_eval\\clarify_fold_test.py
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "frontend"))

import extract_v2            # noqa: E402
import question_planner      # noqa: E402


def n(v) -> int:
    return int(re.sub(r"[^0-9]", "", str(v or "0")) or 0)


def fold(raw: dict, opening: str, qa: list[tuple[str, str]]) -> dict:
    """The exact sequence `streamlit_app._commit` runs when an answer arrives."""
    evidence = question_planner.transcript_for_extraction(opening, qa)
    ex = extract_v2.post_process(raw, evidence)
    fresh = extract_v2._parse_victims(None, evidence)
    if n(fresh) > n(ex.get("victims")):
        ex["victims"] = str(n(fresh))
    return question_planner.apply_answers(ex, qa)


CRASH = "There has been a crash on Ring Road, some people are hurt"
FIRE = "Ek building me aag lag gayi hai"
THEFT = "Someone snatched my phone near the market"

# (name, model's original reading, opening call, answers, minimum victims required)
AT_LEAST = [
    ("stated two, model had said one",
     {"type": "accident", "severity": "high", "location": "Ring Road", "victims": 1},
     CRASH, [("victims", "two people")], 2),
    ("stated three, model had nothing",
     {"type": "fire", "severity": "high", "location": "Paharganj"},
     FIRE, [("victims", "three people")], 3),
    ("Hindi count, model had said one",
     {"type": "fire", "severity": "high", "location": "Paharganj", "victims": 1},
     FIRE, [("victims", "do log")], 2),
    ("a named relative is one casualty",
     {"type": "medical", "severity": "critical", "location": "Lajpat Nagar", "victims": 0},
     "My father collapsed at home, he is not breathing",
     [("victims", "just my father")], 1),
    ("stale model count must not cap a larger answer",
     {"type": "accident", "severity": "medium", "location": "Ring Road", "victims": 1},
     CRASH, [("victims", "four people"), ("location", "Karol Bagh metro")], 4),
]

# The only direction allowed to go down: the caller said outright that nobody is hurt.
EXACTLY_ZERO = [
    ("English denial", {"type": "crime", "severity": "low", "location": "Sarojini",
                        "victims": 0}, THEFT, [("victims", "nobody is hurt")]),
    ("Hindi denial", {"type": "crime", "severity": "low", "location": "Sarojini",
                      "victims": 0}, THEFT, [("victims", "koi ghayal nahi")]),
]

# The answer must reach the field it answers, not just the count.
LOCATION_KEPT = [
    ("mangled address corrected by the answer",
     {"type": "accident", "severity": "high", "location": "Carol Bogg", "victims": 2},
     CRASH, [("location", "Ring Road near Karol Bagh metro station")],
     "ring road near karol bagh metro station"),
]


def main() -> int:
    fails: list[str] = []

    for name, raw, opening, qa, floor in AT_LEAST:
        got = n(fold(raw, opening, qa).get("victims"))
        ok = got >= floor
        if not ok:
            fails.append(f"{name}: caller stated {floor}, folded incident says {got}")
        print(f"  {'PASS' if ok else 'FAIL'}  victims>={floor:<2} {name}  -> {got}")

    for name, raw, opening, qa in EXACTLY_ZERO:
        got = n(fold(raw, opening, qa).get("victims"))
        ok = got == 0
        if not ok:
            fails.append(f"{name}: caller denied injury, folded incident says {got}")
        print(f"  {'PASS' if ok else 'FAIL'}  victims==0  {name}  -> {got}")

    for name, raw, opening, qa, want in LOCATION_KEPT:
        got = str(fold(raw, opening, qa).get("location") or "").lower()
        ok = want in got
        if not ok:
            fails.append(f"{name}: expected location containing {want!r}, got {got!r}")
        print(f"  {'PASS' if ok else 'FAIL'}  location    {name}  -> {got!r}")

    print("\n" + "=" * 78)
    if fails:
        print(f"  {len(fails)} FAILURE(S)")
        for f in fails:
            print(f"    - {f}")
        return 1
    print(f"  All {len(AT_LEAST) + len(EXACTLY_ZERO) + len(LOCATION_KEPT)} fold checks pass.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
