"""Gate: the Stage-2 AI hands the call to a human when it should, and only when it should.

Two failures are possible here and they are not equally bad.

MISSED TRANSFER — the AI keeps a call it cannot handle. That is the one the brief was
written against ("the call should quickly pass on to the operator"), and it is the one
that hurts a caller.

SPURIOUS TRANSFER — the AI hands over a call it was handling fine. Cheap, but not free:
transfer everything and Stage 2 is Stage 1 with extra steps, and the whole claim of the
project evaporates. The FALSE-POSITIVE block below is the guard on that, and it exists
because the obvious implementation of "did the caller ask for a human" matches the bare
word "person", which appears in "a person is hurt" — i.e. in the most ordinary emergency
call there is.

Run:  call-agent\\.venv\\Scripts\\python.exe call-agent\\mtp2_eval\\handoff_test.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "frontend"))

import handoff  # noqa: E402

ALL_SLOTS = {"victims", "location", "hazards"}

MEDICAL = {"type": "medical", "severity": "high", "location": "Karol Bagh",
           "victims": "2", "hazards": [], "services": ["ambulance"]}

# Ordinary calls, mid-dialogue. The agent still has questions it knows how to ask, so it
# is not stuck — it should stay on the line and ask them.
KEEP = [
    ("nothing asked yet, more to learn",
     dict(extracted=MEDICAL, transcript="two people are hurt at Karol Bagh")),
    # Asked about casualties, GOT a usable answer, location still to establish. The
    # planner has a next question, so the agent is converging and stays on the line.
    ("one question answered, another still to ask",
     dict(extracted={"type": "medical", "severity": "high", "location": "a shop"},
          transcript="there has been an accident, two people are hurt",
          asked={"victims"})),
]

TRANSFER = [
    ("caller asks for a human, English", "caller_asked",
     dict(extracted=MEDICAL, transcript="I don't want a machine, let me talk to a person")),
    ("caller asks for a human, Hinglish", "caller_asked",
     dict(extracted=MEDICAL, transcript="mujhe kisi insaan se baat karni hai")),
    ("caller suspects a robot", "caller_asked",
     dict(extracted=MEDICAL, transcript="are you a robot? I need help now")),
    ("extraction blew up", "not_understood",
     dict(extracted=MEDICAL, transcript="...", extraction_error="Sarvam returned no usable JSON")),
    ("nothing understood at all", "not_understood",
     dict(extracted={}, transcript="mmm hello hello")),
    ("language the AI does not answer in", "unsupported_language",
     dict(extracted=MEDICAL, transcript="two people are hurt at Karol Bagh", language="ta")),
    ("repeat caller, already dispatched", "repeat_caller",
     dict(extracted=MEDICAL, transcript="two people are hurt at Karol Bagh",
          prior_calls=2, prior_call_dispatched=True)),
    ("asked everything, still blank", "stalled",
     dict(extracted={"type": "medical", "severity": "high", "location": "somewhere"},
          transcript="please send help", asked=ALL_SLOTS)),
    # Asked the one question that mattered and the answer did not land. There is no
    # further question the planner knows how to ask, so the alternative to transferring
    # is dispatching on a casualty count the caller never confirmed. It goes to a human.
    ("asked, answer unusable, nothing left to ask", "stalled",
     dict(extracted=MEDICAL, transcript="there has been an accident", asked={"victims"})),
    ("location will not resolve", "location_unconfirmed",
     dict(extracted=MEDICAL, transcript="two people are hurt at Karol Bagh",
          needs_location_confirmation=True)),
]

# Real emergency speech that must NEVER be read as "get me a human". Every one of these
# contains a word that a naive cue list would fire on: person, someone, human, machine,
# operator. A transfer here is the AI abandoning a call it understood perfectly.
FALSE_POSITIVE_GUARD = [
    "a person is hurt, please send an ambulance",
    "there is a person lying on the road not moving",
    "someone has been hit by a car near Nehru Place",
    "someone is trapped inside the building",
    "a human body is in the drain, we need police",
    "his hand is stuck in a machine at the factory",
    "the machine operator has been injured, he is bleeding",
    "two people are hurt and one is unconscious",
    "please talk to my mother, she saw everything",
    "I cannot speak to anyone else right now, just send help",
]


def main() -> int:
    failures: list[str] = []

    for name, kwargs in KEEP:
        h = handoff.assess(**kwargs)
        status = "PASS" if not h.transfer else "FAIL"
        if h.transfer:
            failures.append(f"{name}: expected the AI to keep the call, got [{h.code}] {h.reason}")
        print(f"  {status}  keep      {name}")

    for name, want_code, kwargs in TRANSFER:
        h = handoff.assess(**kwargs)
        ok = h.transfer and h.code == want_code
        if not ok:
            failures.append(f"{name}: expected transfer/{want_code}, "
                            f"got transfer={h.transfer} code={h.code!r}")
        print(f"  {'PASS' if ok else 'FAIL'}  transfer  {name}  -> {h.code or 'none'}")

    print("\n  false-positive guard (must all KEEP):")
    for line in FALSE_POSITIVE_GUARD:
        # Give the agent a fully-known incident so the only thing that could transfer this
        # call is the human-request cue misfiring on the caller's words.
        h = handoff.assess(MEDICAL, f"{line} two people are hurt at Karol Bagh")
        if h.transfer:
            failures.append(f"FALSE POSITIVE: {line!r} -> [{h.code}] {h.reason}")
        print(f"  {'PASS' if not h.transfer else 'FAIL'}  {line[:58]}")

    # The caller asking for a person outranks everything, including a call the AI could
    # otherwise have finished. If priority ever inverts, this is where it shows up.
    h = handoff.assess(MEDICAL, "let me talk to a person", asked=ALL_SLOTS,
                       extraction_error="boom", needs_location_confirmation=True)
    if h.code != "caller_asked":
        failures.append(f"priority: caller request should outrank all, got {h.code!r}")
    print(f"\n  {'PASS' if h.code == 'caller_asked' else 'FAIL'}  priority  "
          f"caller request outranks other reasons -> {h.code}")

    print("\n" + "=" * 78)
    if failures:
        print(f"  {len(failures)} FAILURE(S)")
        for f in failures:
            print(f"    - {f}")
        return 1
    total = len(KEEP) + len(TRANSFER) + len(FALSE_POSITIVE_GUARD) + 1
    print(f"  All {total} handoff checks pass.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
