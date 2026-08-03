"""A location the geo-engine is not sure of must not be reported as certain.

    call-agent\\.venv\\Scripts\\python.exe call-agent\\mtp2_eval\\zone_match_test.py

WHY THIS EXISTS
---------------
`fleet_dispatcher.match_zone` decides where the ambulance goes. `ZoneMatch.confident` is
what `question_planner._known_location` reads to decide whether the agent has an address
at all, and what `_dispatch` reads to decide whether the operator must confirm one. A
match that is wrong AND confident is the worst output this system can produce — the module
says so itself: an ambulance sent to a guessed address is worse than one held for two
seconds.

It was producing exactly that. Measured on the live console:

    Laxmi Nagar    ->  JAMIA NAGAR      0.818  confident
    Pitampura      ->  JAITPUR          0.625  confident
    लक्ष्मी नगर     ->  KRISHNA NAGAR    0.609  confident

Opposite ends of Delhi, all three. The Pitampura one reached a real dispatch: an ambulance
from BADARPUR, in the south, for a bus crash in the north-west.

The cause was not the confidence threshold, which is why raising it would not have helped —
0.818 clears any bar worth setting. It was that the GENERIC HALF of a Delhi place name is
most of its characters. `SequenceMatcher("LAXMI NAGAR", "JAMIA NAGAR")` is 0.818 because
six of eleven characters are the shared " NAGAR". The code already refused to let a shared
generic TOKEN carry a match; the character score walked straight past that guard.

WHAT THIS FILE PINS, IN BOTH DIRECTIONS
---------------------------------------
Every fix here narrows what counts as confident, and narrowing is the easy half. The hard
half is not refusing the correct answers, and this project has three separate reasons a
correct location looks odd:

  * Devanagari, transliterated crudely   "करोल बाग"  -> KROL BAG
  * name and suffix fused by that        "जनकपुरी"    -> JANKPURI vs JANAK PURI
  * ASR damage                           "Karol Bagh" heard as "Carol Baja"

All three are real transcripts from this console, and all three must stay confident. A
guard that rejects them is not safer — it makes the agent re-ask an address the caller
already gave correctly, which is its own failure.
"""
from __future__ import annotations

import sys
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "frontend"))

import fleet_dispatcher as fleet  # noqa: E402

PASS, FAIL, SKIP = "PASS", "FAIL", "SKIP"
_results: list[tuple[str, str, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    _results.append((PASS if ok else FAIL, name, detail))
    print(f"  [{PASS if ok else FAIL}] {name}" + (f"   {detail}" if detail else ""))


# Verified wrong on the live console. Each must still RETURN a best guess — the operator
# needs something concrete to correct — but must not be reported as confident.
WRONG = ["Laxmi Nagar", "Pitampura", "लक्ष्मी नगर"]

# Real transcripts this console produced, all correctly matched. Each must stay confident.
RIGHT = [
    ("Karol Bagh", "KAROL BAGH"),
    ("करोल बाग", "KAROL BAGH"),                    # Devanagari
    ("Carol Baja", "KAROL BAGH"),                   # what Whisper actually heard
    ("Ring Road near Karol Bagh", "KAROL BAGH"),    # with a landmark attached
    ("Seelampur", "SEELAM PUR"),
    ("सीलमपुर", "SEELAM PUR"),                      # fused, and vowel-mangled
    ("जनकपुरी", "JANAK PURI"),                      # fused name + suffix
    ("लाजपत नगर", "LAJPAT NAGAR"),
    ("रोहिणी सेक्टर 7", "ROHINI"),
    ("द्वारका सेक्टर 12", "DWARKA"),
    ("नरेला", "NARELA"),
    ("शाहदरा", "SHAHDARA"),
    ("Saket", "SAKET"),
    ("Connaught Place", "CONNAUGHT PLACE"),
    ("Okhla", "OKHLA"),
    ("ओखला फेज 2 की एक फैक्ट्री", "OKHLA"),        # the whole clause, as extracted
]


def main() -> int:
    print("=" * 88)
    print("  match_zone - a guess must not be reported as certain")
    print("=" * 88)

    if not fleet.available():
        print("\n  [SKIP] the optimizer's build artifacts are not present, so there is no")
        print("         zone table to match against. Run the coverage-optimizer steps.")
        return 0

    d = fleet.get_dispatcher()

    print("\nWRONG MATCHES — must not be confident")
    for q in WRONG:
        m = d.match_zone(q)
        if not m:
            check(f"{q!r} returns a best guess", False, "no match at all")
            continue
        check(f"{q!r} -> {m[0].name} is NOT confident", not m[0].confident,
              f"score {m[0].score:.3f} — a wrong zone reported as certain")

    print("\nCORRECT MATCHES — must stay confident")
    for q, expect in RIGHT:
        m = d.match_zone(q)
        if not m:
            check(f"{q!r} matches {expect}", False, "no match at all")
            continue
        top = m[0]
        right_zone = expect.upper() in top.name.upper()
        check(f"{q!r} -> {top.name}", right_zone and top.confident,
              "" if (right_zone and top.confident) else
              f"got {top.name!r} score {top.score:.3f} confident={top.confident}, "
              f"expected {expect!r} and confident")

    print("\n" + "=" * 88)
    print("SUMMARY")
    print("=" * 88)
    failed = [r for r in _results if r[0] == FAIL]
    for verdict, name, detail in failed:
        print(f"  [{verdict}] {name}   {detail}")
    print(f"\n  {len(_results) - len(failed)}/{len(_results)} checks pass")
    if failed:
        print("\n  FAIL — either a guessed address is being reported as certain, or a "
              "correct one is being refused.")
        return 1
    print("\n  PASS — uncertain matches are flagged, correct ones are not.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
