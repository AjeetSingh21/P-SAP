"""When the AI must stop talking and give the call back to a human.

WHY THIS EXISTS
---------------
Stage 2 of this project has the AI answer the 112 call itself. The brief that defined it
was explicit about the limit, twice:

    "whatever the sarvam ai cannot speak or understand, the call should quickly pass on
     to the operator to handle the situation"

    "if the person in emergency is calling again and again and the sarvam is talking to it
     and already understood and did its part, then sarvam ai will transfer the call to the
     operator to talk as well"

An AI that answers emergency calls and cannot hand them back is not a feature, it is a
hazard. This module is the hand-back, and it is the difference between Stage 2 being
demonstrable and Stage 2 being reckless.

THE DECISION IS COMPUTED, NEVER ASKED
-------------------------------------
Same line the rest of the system holds: the LLM never picks the ambulance, and it does not
get to rule on whether it is out of its depth either. "Are you coping?" is the single
question a language model is worst placed to answer — it will produce a confident yes in
the same voice it produces everything else, because fluency is not calibration. Every rule
below is a fact about the call that can be computed from what is already on the table.

FAIL TOWARDS THE HUMAN
----------------------
Every threshold here is deliberately one-sided. A transfer that was not needed costs an
operator thirty seconds. A transfer that was needed and did not happen costs whatever the
caller was ringing about. Those are not symmetric, so nothing in this file is tuned to
reduce transfers — only to make sure the reason is always legible when one happens.

This also inverts the usual risk of cue matching. Elsewhere in this codebase a cue that
fires on the wrong word reroutes a vehicle (see `mtp2_eval/cue_safety.py`, and the `loot`
/ `look` collision that sent police to a cardiac arrest). Here a cue that fires wrongly
routes the call to a trained human. The failure mode of a false positive is a human being
answering an emergency call, which is what happened before any of this existed.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import question_planner

# --- what a caller says when they want a person -------------------------------------
#
# PHRASES, never bare words. "person" alone appears in "a person is hurt" and would
# transfer every genuine casualty call ever made. Each entry below has to be at least a
# verb plus an object before it can match, which is what keeps it off ordinary speech.
#
# Hinglish included because the callers this is built for switch mid-sentence, and a
# caller reduced to asking for a human in their first language is precisely the caller who
# must not be kept talking to a machine.
HUMAN_REQUEST_CUES = (
    "talk to a human", "talk to a person", "talk to someone",
    "speak to a human", "speak to a person", "speak to someone",
    "speak to an operator", "talk to an operator",
    "give me a human", "get me a human", "real person", "a real human",
    "is this a robot", "are you a robot", "are you a machine", "this is a machine",
    "human se baat", "insaan se baat", "aadmi se baat", "kisi se baat karao",
    "operator se baat", "manushya se baat",
)

# The AI answers in these. Anything else and it is guessing at a language it cannot hold a
# conversation in — which the brief calls out as a transfer, not a best effort.
SUPPORTED_LANGUAGES = ("en", "hi", "hinglish")

# How many questions the agent may ask before a call that is going nowhere is somebody
# else's to rescue. The planner only has three slots, so four is already one full pass
# plus a retry — past that it is not converging, and the caller is still waiting.
MAX_QUESTIONS = 4


@dataclass
class Handoff:
    """The decision, plus the sentence an operator reads when the call lands on them."""

    transfer: bool
    code: str = ""
    reason: str = ""
    # What the operator is walking into. Everything the AI did manage to establish, so the
    # human does not restart the call from nothing — a transfer that discards the first
    # ninety seconds is a transfer the caller experiences as being hung up on.
    carry_over: dict = field(default_factory=dict)

    def __bool__(self) -> bool:
        return self.transfer


def _said(transcript: str, cues: tuple[str, ...]) -> str | None:
    low = " ".join(str(transcript or "").lower().split())
    for cue in cues:
        if cue in low:
            return cue
    return None


def _still_unknown(extracted: dict, transcript: str) -> str | None:
    """The next fact the planner would still want, ignoring what has been asked already.

    Deliberately routed through `question_planner.next_slot` with an empty `asked` set
    rather than re-implementing "do we know the location yet". Two definitions of a known
    field is exactly how this drifts: the planner stops asking, this file keeps escalating,
    and nobody can tell which one is right.
    """
    return question_planner.next_slot(extracted, transcript, set())


def assess(
    extracted: dict | None,
    transcript: str = "",
    *,
    asked: set[str] | list[str] | None = None,
    extraction_error: str = "",
    language: str = "",
    needs_location_confirmation: bool = False,
    prior_calls: int = 0,
    prior_call_dispatched: bool = False,
) -> Handoff:
    """Should a human take this call? Checked in order of how badly it is going.

    Every argument is something the app already has when the agent finishes a turn. None
    of it is inferred by a model.
    """
    asked = set(asked or ())
    extracted = extracted or {}

    carry = {
        "type": extracted.get("type"),
        "severity": extracted.get("severity"),
        "location": extracted.get("location"),
        "victims": extracted.get("victims"),
        "hazards": extracted.get("hazards"),
        "questions_asked": sorted(asked),
    }

    # 1. The caller asked for a person. Nothing outranks this, and no confidence score
    #    argues with it. Someone in an emergency who is asking to speak to a human has
    #    already told you the automation is failing them.
    cue = _said(transcript, HUMAN_REQUEST_CUES)
    if cue:
        return Handoff(True, "caller_asked",
                       f"The caller asked to speak to a person (\"{cue}\").", carry)

    # 2. The AI did not understand the call at all. Sarvam raises rather than return a
    #    default incident precisely so this branch exists — see sarvam_llm.extract, which
    #    refuses to emit an invented "medical / medium" when the model returns nothing.
    if extraction_error:
        return Handoff(True, "not_understood",
                       f"The AI could not understand the call ({extraction_error}).", carry)

    if not extracted:
        return Handoff(True, "not_understood",
                       "The AI produced no understanding of the call at all.", carry)

    # 3. A language the AI cannot hold a conversation in. Recognising that a call is in
    #    Tamil is not the same as being able to take it.
    lang = str(language or "").strip().lower()
    if lang and lang not in SUPPORTED_LANGUAGES:
        return Handoff(True, "unsupported_language",
                       f"The call is in a language the AI does not answer in ({lang}).",
                       carry)

    # 4. Calling back about something already in hand. The brief's own example: the AI has
    #    understood and done its part, and the caller is ringing again anyway. That repeat
    #    call is not new information — it is distress, and distress is a human's job.
    if prior_calls > 0 and prior_call_dispatched:
        return Handoff(True, "repeat_caller",
                       f"Caller has rung {prior_calls + 1} times about an incident already "
                       f"dispatched — transferring rather than repeating the AI.", carry)

    # 5. Asked and still none the wiser. The planner has nothing left it knows how to ask,
    #    or the budget is spent, and something that matters is still blank.
    missing = _still_unknown(extracted, transcript)
    if missing:
        exhausted = len(asked) >= MAX_QUESTIONS
        nothing_left_to_ask = question_planner.next_slot(extracted, transcript, asked) is None
        if exhausted or nothing_left_to_ask:
            return Handoff(True, "stalled",
                           f"After {len(asked)} question(s) the AI still does not know the "
                           f"{missing}, and has no further question that would get it.",
                           carry)

    # 6. Cannot place the incident on the map with confidence. The dispatcher already
    #    refuses to act on a weak location match; without a human to confirm the zone the
    #    call simply stops here, so it goes to one now rather than stalling silently.
    if needs_location_confirmation:
        return Handoff(True, "location_unconfirmed",
                       "The location did not match a known zone confidently — an operator "
                       "must confirm it before anything is dispatched.", carry)

    return Handoff(False, "", "The AI has what it needs and is handling the call.", carry)


def summary_line(h: Handoff) -> str:
    """One line for the operator's screen when the call arrives."""
    if not h.transfer:
        return "AI is handling this call."
    known = ", ".join(f"{k}={v}" for k, v in h.carry_over.items()
                      if v not in (None, "", [], "unknown"))
    return f"TRANSFER [{h.code}] {h.reason}" + (f"  Known so far: {known}" if known else "")
