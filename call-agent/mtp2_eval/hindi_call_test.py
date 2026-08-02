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
