"""The guard that decides a transcript is decoder noise rather than a caller.

    call-agent\\.venv\\Scripts\\python.exe call-agent\\mtp2_eval\\junk_guard_test.py

WHY THIS EXISTS
---------------
Whisper's `small` model, fed audio it cannot place, does not fail — it collapses. It emits
one token over and over, hundreds of times, and returns that as a transcript. It is long,
so a word-count test waves it through; it is confident, so nothing downstream doubts it.

`asr.is_junk_transcript` is the only thing standing between that and the dispatcher. When
it says junk, the agent says "I could not make that out" and asks again — safe, and cheap.
When it misses, the extractor reads the noise as an ANSWER, `question_planner` marks the
slot filled, and the agent moves on believing it understood a caller it did not hear. In a
112 console that is the difference between asking twice and dispatching on a hallucination.

Both cases below were produced by this project's own console, on real recordings from
`text-analyzer/recording/`, transcribed by the real model. Neither is invented:

  * the Kannada case was CAUGHT by the original rule, and must stay caught;
  * the Devanagari case was MISSED. Four real words at the start of the clip diluted the
    distinct-token ratio just enough — 5 distinct out of 24 words, against a threshold of
    `max(2, 24 // 8) = 3` — and the agent accepted twenty repetitions of one syllable as
    the caller's answer and asked its next question.

The negative cases matter as much: this guard rejecting real speech means telling someone
in an emergency that they were not understood, so every one of them is a transcript this
console actually produced from a real recording.
"""
from __future__ import annotations

import sys
from pathlib import Path

# The whole point of this file is Indic text, and a Windows console is cp1252 by default -
# printing a Devanagari transcript to it raises UnicodeEncodeError and takes the test down
# before it can report anything. `errors="replace"` keeps a mangled glyph from being
# mistaken for a failing check.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):       # already wrapped, or not a real console
        pass

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "frontend"))

import asr  # noqa: E402

PASS, FAIL = "PASS", "FAIL"
_results: list[tuple[str, str, str]] = []


def expect(is_junk_expected: bool, label: str, text: str,
           expecting_answer: bool = False) -> None:
    got = asr.is_junk_transcript(text, expecting_answer=expecting_answer)
    ok = got == is_junk_expected
    _results.append((PASS if ok else FAIL, label, "" if ok else
                     f"expected junk={is_junk_expected}, got {got}"))
    verdict = PASS if ok else FAIL
    shown = text if len(text) <= 68 else text[:65] + "..."
    print(f"  [{verdict}] {label}")
    print(f"         {shown}")


# --- decoder collapse: MUST be rejected ------------------------------------------------

# Verbatim from the console: every one of the 74 tokens was identical.
KANNADA_LOOP = "ಈ " * 74

# The real miss. Preamble, then one token twenty times over.
DEVANAGARI_LOOP = "तो बज़़ा निर " + "विटोर्या " * 20

# The failure the original rule was written for, kept so it cannot regress.
LATIN_LOOP = "vo " * 40


# --- real speech: MUST be accepted -----------------------------------------------------
# All four came back from this console, from real recordings, and were extracted correctly.

REAL = [
    ("a real accident report",
     "Hello, there is an accident happened here at Kolkata, Ginkshan, road number 4, "
     "a car collided with a truck. Two persons died on this spot."),
    ("a real casualty count",
     "There are two people injured in the collision and one person died on the spot."),
    ("a real hazard report",
     "I think like the oil is leaking out so fire will occur soon."),
    ("a real report with a repeated common word",
     "There is an accident happened here at Kolkata Junction, Road number 4 at Food "
     "Signal find. A car collided with a truck 2% died on the spot."),
]


def main() -> int:
    print("=" * 88)
    print("  is_junk_transcript - decoder collapse must not reach the dispatcher")
    print("=" * 88)

    print("\nDECODER COLLAPSE (must be rejected)")
    expect(True, "Kannada single-token loop, 74 tokens", KANNADA_LOOP)
    expect(True, "Devanagari loop behind four real words", DEVANAGARI_LOOP)
    expect(True, "Latin single-token loop", LATIN_LOOP)

    print("\nSHORT / EMPTY (must be rejected)")
    expect(True, "empty", "")
    expect(True, "one word", "hello")
    expect(True, "a known silence hallucination", "thank you")

    print("\nA SHORT ANSWER IS NOT A SHORT CLIP (the agent asked, and is waiting)")
    # The three-word floor above is right for unprompted audio and exactly wrong for an
    # ANSWER. On a live voice call the agent asked "how many people are injured?", the
    # caller said "two", Whisper transcribed it perfectly as "2" — and it was discarded
    # here, before `question_planner` ever saw it, so the agent told a correct answer
    # "Sorry, I could not make that out" and asked again. Fixing the planner had fixed
    # only TYPED answers; every SPOKEN one-word answer still failed, which is the whole
    # point of a voice console.
    for answer in ("2", "two", "दो", "एक", "no", "नहीं", "yes petrol is leaking"):
        expect(False, f"answering, kept: {answer!r}", answer, expecting_answer=True)

    # ...but a hallucination is a hallucination whether or not a question was asked, and a
    # collapsed decode is never an answer. Relaxing the LENGTH rule must not relax these.
    for junk in ("you", "thank you", "Thanks for watching.", KANNADA_LOOP, DEVANAGARI_LOOP):
        expect(True, f"answering, still refused: {junk[:26]!r}", junk, expecting_answer=True)

    # And the floor still holds when nobody asked anything.
    for short in ("2", "hello"):
        expect(True, f"unprompted, still refused: {short!r}", short)

    print("\nREAL SPEECH (must be accepted)")
    for label, text in REAL:
        expect(False, label, text)

    print("\n" + "=" * 88)
    print("SUMMARY")
    print("=" * 88)
    failed = [r for r in _results if r[0] == FAIL]
    for verdict, label, detail in _results:
        print(f"  [{verdict}] {label}" + (f"  — {detail}" if detail else ""))
    print(f"\n  {len(_results) - len(failed)}/{len(_results)} checks pass")
    if failed:
        print("\n  FAIL — decoder noise can still reach the dispatcher, or real "
              "speech is being refused.")
        return 1
    print("\n  PASS — collapse is rejected, real speech is not.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
