"""A caller speaking Hindi must be understood, and answered, in Hindi.

    call-agent\\.venv\\Scripts\\python.exe call-agent\\mtp2_eval\\hindi_call_test.py

WHY THIS EXISTS
---------------
This console is for 112 in India, where callers speak Hindi under stress. Whisper
transcribes that speech into DEVANAGARI. Every cue table in this project was written in
English and *romanised* Hinglish — `do`, `log`, `ghayal`, `aag lag`, `dhuan`, `chaku` —
which matches someone TYPING Hinglish and matches nothing at all from someone SPEAKING.

The consequences were not subtle. A caller said "दो लोग घायल हैं" — two people are injured,
the single most important fact in the call — and the agent replied "Sorry, I could not use
that" and asked again, because the answer could never satisfy the check. A caller said
"गाड़ी से पेट्रोल लीक हो रहा है" and no hazard was recorded, so no fire engine was
considered. Both were found by driving a real Hindi call through the live console.

The negative cases are here for the same reason the positive ones are: these patterns must
not fire on ordinary Hindi that mentions no casualty and no danger, or the agent will stop
asking the questions it exists to ask.

AND THE ANSWERS, NOT ONLY THE STORY
-----------------------------------
The same call was driven again and failed one step later. The agent asked, in Hindi,
"कितने लोग घायल हैं?" — how many people are injured? The caller answered the way every real
person answers a direct question, with just the number: "दो". Two. The planner rejected it
and asked the same question again. So did "2", "एक", "two", "नहीं", "बस दो", "तीन जने". The
only answer that got through was a caller volunteering a whole sentence, which is exactly
what a caller stops doing once you ask them something.

The fix is not to accept bare numbers — a bare number adrift in a transcript is a car, a
floor, a house number, and the extractor invents victims="1" out of nothing. It is to
notice that the agent had JUST ASKED. So this file now pins both halves, and the second
half is the one that will decay silently if it is not pinned: the SAME word, in the SAME
call, must still be refused when nobody asked for it.
"""
from __future__ import annotations

import sys
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")   # cp1252 console vs Devanagari
    except (AttributeError, ValueError):
        pass

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "frontend"))

import extract_v2 as ex          # noqa: E402
import question_planner as qp    # noqa: E402

PASS, FAIL = "PASS", "FAIL"
_results: list[tuple[str, str, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    _results.append((PASS if ok else FAIL, name, detail))
    print(f"  [{PASS if ok else FAIL}] {name}" + (f"   {detail}" if detail else ""))


def main() -> int:
    print("=" * 88)
    print("  a Hindi caller is understood, and answered, in Hindi")
    print("=" * 88)

    print("\nCASUALTY COUNT SPOKEN IN HINDI")
    for text, expected in [
        ("दो लोग घायल हैं, एक आदमी का बहुत खून बह रहा है", True),
        ("एक आदमी घायल है", True),
        ("तीन बच्चे अंदर फंसे हैं", True),
        ("चार लोगों को चोट आई है", True),
        ("कोई घायल नहीं है", True),          # a denial is an answer
        ("करोल बाग में एक्सीडेंट हो गया है", False),
        ("आग लग गई है", False),
    ]:
        got = qp._known_victims({}, text)
        check(f"known={got!s:5} {text}", got == expected,
              "" if got == expected else f"expected {expected}")

    print("\nMIXED SCRIPT — HOW DELHI ACTUALLY TALKS")
    # A Devanagari count beside an English noun matched neither a Hindi-only nor an
    # English-only pattern, so the commonest phrasing of all was the one that failed. The
    # count and the noun are independent; either may be in either script.
    for text, expected in [
        ("दो people injured हैं", True),
        ("two लोग घायल हैं", True),
        ("Bhai Karol Bagh mein accident हो गया है", False),   # no count, still must ask
    ]:
        got = qp._known_victims({}, text)
        check(f"known={got!s:5} {text}", got == expected,
              "" if got == expected else f"expected {expected}")

    print("\nSHORT CUES MUST NOT FIRE INSIDE LONGER WORDS")
    # `do` is a Hindi count AND an English verb. Without a boundary that survives a matra,
    # this is either a false positive here or a missed count above — it must be neither.
    for text in ("do you know where the hospital is", "मेरा फोन छीन लिया"):
        got = qp._known_victims({}, text)
        check(f"known=False {text}", got is False, "" if got is False else "false positive")

    print("\nENGLISH IS UNCHANGED")
    for text, expected in [
        ("two people are injured", True),
        ("nobody is hurt", True),
        ("there has been a crash on ring road", False),
    ]:
        got = qp._known_victims({}, text)
        check(f"known={got!s:5} {text}", got == expected,
              "" if got == expected else f"expected {expected}")

    # ------------------------------------------------------------------ answers
    # Everything below goes through `transcript_for_extraction`, which is what actually
    # builds the evidence string in a live call. Testing the regexes directly would prove
    # the patterns work and prove nothing about whether an answer reaches them.
    OPENING = "करोल बाग में एक्सीडेंट हो गया है"

    def asked(slot: str, answer: str) -> str:
        """The evidence after the agent asked about `slot` and the caller said `answer`."""
        return qp.transcript_for_extraction(OPENING, [(slot, answer)])

    print("\nA TERSE ANSWER IS AN ANSWER — 'कितने लोग घायल हैं?' -> just the number")
    # The commonest answer there is, in every form a real caller gives it: bare counts in
    # both scripts, bare denials, and the hedges people put in front of a number.
    for answer in ("दो", "2", "एक", "तीन", "two", "3 log",
                   "नहीं", "कोई नहीं", "no", "nobody",
                   "बस दो", "सिर्फ एक", "करीब तीन", "shayad do", "maybe two",
                   "तीन जने", "कई"):
        got = qp._known_victims({}, asked("victims", answer))
        check(f"answered victims: {answer!r}", got is True,
              "" if got else "the agent would ask the same question again")

    print("\n...AND THE NUMBER IN IT REACHES THE INCIDENT")
    # Knowing not to ask again is worthless if the count is thrown away: the caller has
    # been made to state it and the dispatcher still under-sends. Floors only — every rule
    # in `apply_answers` may raise the count and none may lower it.
    for answer, floor in (("दो", 2), ("2", 2), ("एक", 1), ("two", 2), ("बस दो", 2),
                          ("तीन जने", 3), ("करीब तीन", 3), ("shayad do", 2),
                          ("maybe two", 2), ("3 log", 3)):
        folded = qp.apply_answers({"type": "accident", "severity": "high",
                                   "location": "Karol Bagh", "victims": "0"},
                                  [("victims", answer)])
        n = int(str(folded.get("victims") or "0").strip() or 0)
        check(f"victims>={floor} from {answer!r}", n >= floor,
              "" if n >= floor else f"got {n}")

    # A failed read must never LOWER a count. Under-counting under-dispatches.
    lowered = int(str(qp.apply_answers({"type": "accident", "victims": "3"},
                                       [("victims", "एक")]).get("victims") or 0))
    check("a smaller answer does not lower a larger prior count", lowered >= 3,
          "" if lowered >= 3 else f"got {lowered}")

    print("\nTHE SAME WORDS, UNPROMPTED, ARE STILL NOT AN ANSWER")
    # THE ANTI-HALLUCINATION GUARD. The noun requirement exists because the extractor
    # returns victims="1" for calls where nobody mentioned a person at all; a bare number
    # floating in a narrative is a car, a floor, a house number. Nothing above is allowed
    # to reach a turn the agent did not ask for.
    for stray in ("दो", "2", "एक", "two", "नहीं", "बस दो", "तीन जने"):
        got = qp._known_victims({}, qp.transcript_for_extraction(f"{OPENING} {stray}", []))
        check(f"unprompted {stray!r} is not a casualty count", got is False,
              "" if got is False else "a bare number satisfied the slot")

    print("\nAN ANSWER SETTLES THE SLOT IT ANSWERED, AND NO OTHER")
    # The relaxation is safe only because the tag names one slot. A caller who says "दो"
    # when asked WHERE they are has told us nothing about casualties.
    for slot in ("location", "hazards"):
        for answer in ("दो", "2", "तीन जने", "नहीं"):
            got = qp._known_victims({}, asked(slot, answer))
            check(f"{answer!r} answered to {slot} does not settle victims", got is False,
                  "" if got is False else "a bare answer leaked across slots")

    print("\n\"I DON'T KNOW\" IS NOT AN ANSWER — IT IS A CALLER WHO CANNOT TELL US")
    # Reading it as a denial would record ZERO casualties for a caller who said no such
    # thing. It has to land nowhere, so the re-ask policy gets its turn.
    for answer in ("पता नहीं", "मुझे नहीं पता", "pata nahi", "I don't know", "not sure"):
        got = qp._known_victims({}, asked("victims", answer))
        check(f"victims still unknown after {answer!r}", got is False,
              "" if got is False else "read as an answer")

    print("\nTHE HAZARD QUESTION IS A YES/NO ONE — AND A NAMED DANGER ANSWERS IT BETTER")
    CRASH = {"type": "accident"}
    for answer in ("हाँ", "हां", "नहीं", "yes", "no", "कुछ नहीं",
                   "पेट्रोल", "आग", "चाकू", "हाँ पेट्रोल"):
        got = qp._known_hazards(CRASH, set(), asked("hazards", answer))
        check(f"answered hazards: {answer!r}", got is True,
              "" if got else "handoff would still call this call stalled")
    for label, ev in (("nobody asked", qp.transcript_for_extraction(OPENING, [])),
                      ("caller cannot tell", asked("hazards", "पता नहीं")),
                      ("answered about injuries instead", asked("victims", "दो"))):
        got = qp._known_hazards(CRASH, set(), ev)
        check(f"hazards still unknown: {label}", got is False,
              "" if got is False else "hazards settled by something that was not an answer")

    print("\nA BARE PLACE NAME IS AN ANSWER — BUT ONLY IF A VEHICLE CAN BE SENT THERE")
    # No relaxation here on purpose. `apply_answers` already writes a bare answer straight
    # into `location`, so it reaches the check unaided; what must NOT soften is the check
    # itself. "Carol Bogg" is a plausible string and an ambulance on the other side of
    # Delhi, so routability, not plausibility, is the test.
    for answer in ("रोहिणी सेक्टर 7", "Karol Bagh", "करोल बाग"):
        folded = qp.apply_answers({"type": "accident", "location": "Carol Bogg"},
                                  [("location", answer)])
        landed = str(folded.get("location") or "").strip() == answer
        check(f"bare place name lands: {answer!r}", landed,
              "" if landed else f"got {folded.get('location')!r}")
        check(f"and is routable: {answer!r}", qp._known_location(folded) is True)

    # The re-ask is only observable where the geo-engine can actually refuse an address.
    # `_known_location` falls back to a string test when the optimizer's build artifacts
    # are absent, and a check that silently inverts on a machine without them is worse than
    # one that says out loud it did not run.
    try:
        import fleet_dispatcher as _fleet
        geo_live = _fleet.available()
    except Exception:                                    # noqa: BLE001
        geo_live = False
    if geo_live:
        unroutable = qp.apply_answers({"type": "accident", "location": "Carol Bogg"},
                                      [("location", "zzz qqq")])
        ev = asked("location", "zzz qqq")
        again = qp.next_slot(unroutable, ev, {"victims", "hazards"}) == "location"
        check("an answer the geo-engine cannot route is asked again", again,
              "" if again else "an unroutable location was accepted as known")
    else:
        print("  [ .. ] geo-engine build data absent — routability re-ask not exercised")

    print("\nHAZARDS NAMED IN HINDI")
    for text, expected in [
        ("गाड़ी से पेट्रोल लीक हो रहा है", "fuel leak"),
        ("आग लग गई है", "fire"),
        ("चारों तरफ धुआं है", "smoke"),
        ("गैस सिलेंडर फट गया", "gas leak"),
        ("उसके पास चाकू है", "weapon"),
        ("तीन बच्चे अंदर फंसे हैं", "trapped"),
        ("इमारत गिर गई, मलबा पड़ा है", "collapse"),
    ]:
        got = ex._reported_hazards("CALLER: " + text)
        check(f"{expected:10} <- {text}", expected in got,
              "" if expected in got else f"got {got}")

    print("\nNO HAZARD WHERE NONE WAS NAMED")
    for text in ("कोई खतरा नहीं है", "करोल बाग में एक्सीडेंट हो गया है", "nothing dangerous here"):
        got = ex._reported_hazards("CALLER: " + text)
        check(f"no hazard <- {text}", got == [], "" if got == [] else f"got {got}")

    print("\nTHE AGENT ANSWERS IN THE CALLER'S LANGUAGE")
    check("Devanagari is detected as Hindi",
          qp.caller_speaks_hindi("करोल बाग में एक्सीडेंट हो गया है"))
    check("plain English is not",
          not qp.caller_speaks_hindi("there has been a crash on ring road"))
    for slot in qp.SLOTS:
        en, hi = qp.question_for(slot), qp.question_for(slot, hindi=True)
        check(f"{slot}: a Hindi question exists and differs from the English one",
              bool(hi) and hi != en and qp.caller_speaks_hindi(hi))
        check(f"{slot}: English is still the default", not qp.caller_speaks_hindi(en))

    print("\n" + "=" * 88)
    print("SUMMARY")
    print("=" * 88)
    failed = [r for r in _results if r[0] == FAIL]
    for verdict, name, detail in failed:
        print(f"  [{verdict}] {name}   {detail}")
    print(f"\n  {len(_results) - len(failed)}/{len(_results)} checks pass")
    if failed:
        print("\n  FAIL — a Hindi caller is not being understood or not being answered.")
        return 1
    print("\n  PASS — Hindi is read as well as English, and answered in kind.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
