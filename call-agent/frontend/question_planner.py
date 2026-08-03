"""What to ask next — decided by a deterministic slot-filler, not by the LLM.

WHY THIS EXISTS
---------------
Left to ask its own questions, the local Gemma asked for the caller's address FOUR TIMES
IN A ROW, burned every turn of the call, and never once asked whether anyone was hurt —
the single question the whole exercise needed, because 60% of the dataset's calls never
state a casualty count. A dispatcher that cannot get past the address is not a dispatcher.

This is the same rule that already governs the rest of the system, applied one level up:

    the LLM must never pick the ambulance  ->  the LLM must never pick the AGENDA.

WHAT is still unknown is a fact about the extracted incident — it is computable, and so it
is computed. HOW to say it is language, and that is the LLM's job (or a template, when the
model is too small to be trusted with even that). The agent therefore asks each question
AT MOST ONCE, in a fixed priority order, and stops when it has what it needs.

That priority order is a triage decision, not a UI one. Casualties first: how many people
are hurt determines how many ambulances roll, and it is the thing callers least often
volunteer. Location next — you cannot send anything anywhere without it. Hazards last:
they change what you send, not whether you send.
"""
from __future__ import annotations

import re

# Ask in this order. Each slot is asked at most once — that alone kills the address loop.
SLOTS = ("victims", "location", "hazards")

_QUESTIONS = {
    "victims": "Is anyone hurt? How many people are injured?",
    "location": "Where exactly is this? Give me a landmark or the area name.",
    "hazards": "Is there anything dangerous there right now — fire, smoke, "
               "a weapon, leaking fuel?",
}

# Answering a Hindi caller in English is not a cosmetic flaw on a 112 line: the whole
# reason this console exists is that real callers here speak Hindi under stress, and a
# question they have to translate before they can answer is a question that costs seconds
# nobody has. The agent follows the CALLER's language rather than picking one.
#
# The hazard question keeps naming the specific dangers, exactly as the English one does -
# `extract_v2._reported_hazards` reads only the caller's turns, so naming them here cannot
# contaminate the extraction.
_QUESTIONS_HI = {
    "victims": "क्या कोई घायल है? कितने लोग घायल हैं?",
    "location": "यह जगह कहाँ है? कोई लैंडमार्क या इलाके का नाम बताइए।",
    "hazards": "वहाँ इस वक़्त कोई ख़तरा है — आग, धुआँ, कोई हथियार, या पेट्रोल लीक?",
}

# Devanagari anywhere in what the caller said. Whisper transcribes spoken Hindi into this
# block, so its presence is the most reliable signal available that the caller is not
# speaking English - more reliable than asking the model, and free.
_DEVANAGARI = re.compile(r"[ऀ-ॿ]")


def caller_speaks_hindi(transcript: str) -> bool:
    return bool(_DEVANAGARI.search(transcript or ""))

# Location values that are not locations. The dataset's ground truth is six generic nouns
# ("house", "street", "shop"...), and a caller who says only "a shop" has told the
# dispatcher nothing — you cannot route a vehicle to "a shop". Treat these as UNKNOWN so
# the agent asks for a real one, which is the entire point of having a dialogue.
_GENERIC_PLACES = {
    "house", "home", "shop", "street", "highway", "apartment", "parking area",
    "parking", "building", "road", "a shop", "a house", "my house", "here",
    "unknown", "not sure", "somewhere",
}


def _known_location(ex: dict) -> bool:
    """Known means DISPATCHABLE — the geo-engine can actually resolve it to a zone.

    A location that merely looks like words is not a location. Whisper heard "Karol Bagh"
    as "Carol Bogg"; the string is non-empty, non-generic, and perfectly plausible, so the
    old check passed it as known and the agent never asked again. The geo-engine then
    matched "Carol Bogg" to AMAR COLONY at 0.44 confidence — the other side of Delhi. The
    ambulance would have driven to the wrong address, and nothing in the pipeline objected.

    So the test for "do we know where this is" is the only one that means anything: can we
    ROUTE a vehicle there? If the zone match is below the dispatcher's confidence bar, we
    do not know the location, whatever the transcript says — and the agent asks again,
    exactly as a human call-taker confirms an address they did not catch.
    """
    loc = str(ex.get("location") or "").strip()
    norm = re.sub(r"^(near|at|in|on|the|a|an|my|our)\s+", "", loc.lower()).strip()
    if not norm or norm in _GENERIC_PLACES or len(norm) <= 2:
        return False

    # Ask the real geo-engine. If the optimizer's data isn't present we cannot check
    # routability, so fall back to the string test rather than block the whole dialogue.
    try:
        import fleet_dispatcher as fleet
        if not fleet.available():
            return True
        m = fleet.get_dispatcher().match_zone(loc)
        return bool(m) and m[0].confident
    except Exception:                      # noqa: BLE001 - never let this break the call
        return True


def _known_victims(ex: dict, transcript: str) -> bool:
    """Only counts as known if the CALLER said it — not if the model guessed it.

    The extractor happily returns victims="1" for a call in which nobody mentioned a
    person at all. Accepting that as "known" is how the agent talks itself out of asking
    the one question that matters. So the transcript must actually contain a number or a
    denial of injury.

    Two readings, and which one applies depends on whether the caller was ANSWERING — see
    "WHAT WAS JUST ASKED" below. Unprompted narrative still has to carry a count AND the
    people it counts; an answer to the question "how many people are injured?" does not,
    because the question already supplied the people.
    """
    t = (transcript or "").lower()
    if re.search(r"\b(no one|nobody|not hurt|no injuries|koi ghayal nahi)\b", t) or \
       re.search(r"कोई\s+(भी\s+)?(घायल|ज़ख्मी|जख्मी)?\s*नहीं", t):
        return True
    if _VICTIMS.search(t):
        return True
    return any(_answers_victims(said) for said in answers_to("victims", transcript))


# Whisper transcribes spoken Hindi into DEVANAGARI, not into the romanised spelling the
# pattern above expects. So a caller who said "दो लोग घायल हैं" — two people are injured,
# the single most important fact in the call — left `victims` UNKNOWN, and the agent asked
# for it again, and again, because the answer it was given could never satisfy it. The
# romanised alternatives (ek, do, log, ghayal) only ever matched callers TYPING Hinglish;
# for anyone actually speaking Hindi they were dead letters.
#
# Same shape as the pattern above: a count, then a word for the people it counts, within a
# short window — Hindi puts them in that order too ("दो लोग घायल हैं" = two people injured
# are), so the window does not need widening.
# ONE pattern across both scripts rather than one per script, because real callers here do
# not pick a script and stay in it. "दो people injured हैं" is not a corner case, it is how
# Delhi talks — and a Devanagari count beside an English noun matched NEITHER a
# Hindi-only nor an English-only pattern, so the most common phrasing of all was the one
# phrasing that failed. The count and the noun are independent: either may be in either
# script.
#
# `\b` CANNOT be used here, and the reason is worth stating because it is invisible and it
# silently broke the commonest Hindi phrasing of all. "दो" ends in a combining vowel sign
# (U+094B), which is Unicode category Mn — not alphanumeric — so between "दो" and the space
# after it there are two NON-word characters and therefore NO word boundary. `\bदो\b` never
# matched, while `\btwo\b` did, and the bug read as "Hindi numbers do not work" when it was
# really "the anchor does not survive a matra". `extract_v2._starts_word` avoids `\w` for
# exactly this reason.
#
# Explicit boundaries that count Devanagari — letters AND matras — as part of a word give
# the anchor back, and still keep "do" from firing inside "door".
_B = r"(?<![0-9A-Za-zऀ-ॿ])"
_E = r"(?![0-9A-Za-zऀ-ॿ])"

_COUNT = (r"(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|"
          r"ek|do|teen|char|paanch|"
          r"एक|दो|तीन|चार|पाँच|पांच|छह|छः|सात|आठ|नौ|दस|कई)")
_PEOPLE = (r"(?:person|people|man|woman|child|kid|injured|hurt|victim|aadmi|log|ghayal|"
           r"लोग|लोगों|आदमी|व्यक्ति|बच्चा|बच्चे|बच्ची|औरत|महिला|पुरुष|"
           r"घायल|ज़ख्मी|जख्मी|मरीज|मरीज़|यात्री|सवारी)")
_VICTIMS = re.compile(_B + _COUNT + _E + r"[^।.?!]{0,24}" + _PEOPLE)


# ===========================================================================
# WHAT WAS JUST ASKED — context is what turns a word into an answer
# ===========================================================================
# The agent asked, in Hindi, "कितने लोग घायल हैं?" — how many people are injured? The caller
# answered the way every real person answers a direct question: "दो". Two. `_known_victims`
# rejected it, so the agent asked the SAME question again, and the call burned a turn on a
# fact it had already been given. Every terse answer failed identically — "2", "एक", "two",
# "नहीं", "बस दो", "तीन जने". The ONLY thing that passed was "दो लोग" — a caller
# volunteering a whole sentence, which is exactly what a caller stops doing the moment you
# ask them something specific. The clarifying-question feature could not read the answers to
# its own questions.
#
# THE NOUN REQUIREMENT IS NOT THE BUG AND MUST NOT BE DELETED. It is there because the
# extractor returns victims="1" for calls in which nobody mentions a person at all, and
# accepting that is how the agent talks itself out of asking the one question that matters.
# A bare number floating somewhere in a long transcript is genuinely weak evidence: it is a
# number about SOMETHING — a car, a floor, a phone, a house number.
#
# What changes is not the evidence, it is the CONTEXT. "दो" adrift in an unprompted
# narrative is weak. "दो" spoken immediately after we asked how many people are injured is a
# casualty count and cannot be anything else, because we supplied the noun ourselves when we
# asked. Same word, different standing. So the strict narrative rule stays exactly as it
# was, and a SECOND, looser reading applies to answers — and only to answers.
#
# HOW THE PLANNER KNOWS WHAT IT ASKED
# -----------------------------------
# It already wrote it down. `transcript_for_extraction` tags each answer with the slot it
# answers — "Caller, asked about injuries: दो" — so the extractor keeps the question's
# INTENT without its vocabulary. Those tags are read back here.
#
# Read back rather than passed in, and that is a deliberate choice against the obvious one
# (hand `session.pending_slot` to `next_slot`):
#
#   * `next_slot` has five callers — `console/session.py`, `frontend/streamlit_app.py`,
#     `handoff.py`, and two eval harnesses. A new argument would have to be threaded through
#     every one of them, and any caller that did not pass it would silently get the old
#     "answers do not count" behaviour back. A bug that reappears as an OMISSION is a bug
#     that reappears.
#   * `pending_slot` is cleared the instant the answer arrives, and slot state is recomputed
#     several times per turn and again when the call closes. The transcript is durable; a
#     mutable field on a session object is not.
#   * One representation of "what was asked". Two is how these things drift apart.
#
# The tag names ONE slot, so an answer can only ever satisfy the slot it answered. A bare
# "दो" given as an answer to "where is this?" settles nothing about casualties, which is the
# whole reason the relaxation is safe.

# What the caller's answer was ABOUT — neutral tags that carry the context of the question
# without carrying its words. Written by `transcript_for_extraction`, read by `answers_to`.
_ANSWER_TAG = {
    "victims": "Caller, asked about injuries",
    "location": "Caller, asked where it is",
    "hazards": "Caller, asked about dangers present",
}

_SLOT_FOR_TAG = {tag: slot for slot, tag in _ANSWER_TAG.items()}
_ANSWER_LINE = re.compile(
    r"^(" + "|".join(re.escape(t) for t in _ANSWER_TAG.values()) + r"):\s*(.*)$")


def answers_to(slot: str, transcript: str) -> list[str]:
    """Everything the caller said in answer to THIS slot's question, in order.

    An untagged line — the caller's opening words, or a turn they volunteered while no
    question was outstanding — is deliberately not an answer to anything. That is the
    anti-hallucination guard: unprompted narrative gets the strict reading, always.
    """
    out = []
    for line in (transcript or "").splitlines():
        m = _ANSWER_LINE.match(line.strip())
        if m and _SLOT_FOR_TAG.get(m.group(1)) == slot:
            said = m.group(2).strip()
            if said:
                out.append(said)
    return out


# The caller does not know what we cannot read, so every phrasing a person actually uses
# has to be here. Split three ways because they mean three different things:
#
#   a NUMBER    -> that many are hurt
#   a DENIAL    -> nobody is hurt; still an answer, and a complete one
#   "I DON'T KNOW" -> NOT an answer. It is the caller telling us they cannot give this
#                     fact. Left out of both sets on purpose, so the answer lands nowhere,
#                     `session._answer_landed` sees the incident unmoved, and the existing
#                     one-re-ask policy gets its turn — which is what a human call-taker
#                     does when someone says "I can't tell". Reading it as a denial would
#                     record ZERO casualties for a caller who said no such thing.
_DONT_KNOW = re.compile(
    r"(?:pata\s*nah|nahi\s*pata|patha\s*nah|malum\s*nah|maloom\s*nah|"
    r"पता\s*नहीं|नहीं\s*पता|मालूम\s*नहीं|मुझे\s*नहीं|"
    r"don'?t\s+know|do\s+not\s+know|dunno|no\s+idea|not\s+sure|can'?t\s+tell)")

# "No" on its own. Bounded with the same Devanagari-aware anchors as the count, for the
# same reason: `\b` does not survive a matra, and "नहीं" is nothing but matras and letters.
_DENIAL = re.compile(
    _B + r"(?:no|nope|nah|nahi|nahin|nhi|none|nobody|no\s+one|zero|"
    r"koi\s+nahi|kuch\s+nahi|"
    r"नहीं|नही|कोई\s+(?:भी\s+)?नहीं|कुछ\s+नहीं)" + _E)

# Yes. Only ever consulted for the hazard question, which is the only yes/no one we ask.
_AFFIRM = re.compile(
    _B + r"(?:yes|yeah|yep|yup|haan|han|haa|ji\s+haan|bilkul|sahi|"
    r"हाँ|हां|जी|जी\s+हाँ|बिल्कुल|सही)" + _E)

# Same tokens as `_COUNT` above, with the values attached — kept in lockstep with it by
# hand rather than derived, because widening `_COUNT` also widens the strict narrative
# pattern `_VICTIMS`, and that is a change with a different risk profile that should never
# happen as a side effect of teaching the planner to read answers.
#
# "कई" (several) is in `_COUNT` and deliberately absent here: it ANSWERS the question — the
# caller has told us it is more than one — without giving a number. So it settles whether to
# ask again, and contributes nothing to the count, which is exactly right.
_COUNT_VALUE = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "ek": 1, "do": 2, "teen": 3, "char": 4, "paanch": 5,
    "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पाँच": 5, "पांच": 5,
    "छह": 6, "छः": 6, "सात": 7, "आठ": 8, "नौ": 9, "दस": 10,
}
_BARE_COUNT = re.compile(_B + _COUNT + _E)


def _answer_count(said: str) -> int | None:
    """The number in an answer to "how many people are injured?", or None.

    The FIRST count wins, because the hedges real callers put in front of a number come
    before it and are not numbers themselves: "बस दो" (just two), "करीब तीन" (about three),
    "shayad do", "maybe two", "तीन जने" (three people, in a classifier the extractor's
    person-word list has never heard of). Each of those is a caller answering precisely, and
    each of them parsed to nothing.

    A hedge is NOT filtered out here, and "I don't know" is not filtered out either — those
    two decisions come apart on purpose. "मुझे नहीं पता, शायद दो" does not SETTLE the
    question (`_answers_victims` refuses it, so the agent may put it again), but the number
    the caller did offer is still recorded. Keeping the estimate and keeping the question
    open is the combination that costs nothing: the count can only ever go up from here.
    """
    m = _BARE_COUNT.search((said or "").lower())
    if not m:
        return None
    tok = m.group(0)
    return int(tok) if tok.isdigit() else _COUNT_VALUE.get(tok)


def _answers_victims(said: str) -> bool:
    """Is this a real answer to "how many people are injured?"

    A count settles it. So does a denial — "नहीं", "कोई नहीं", "no", "nobody" — which is an
    answer of ZERO and is the second commonest thing a caller says. "I don't know" is not an
    answer and is excluded above, so the re-ask policy still gets a chance at it.
    """
    if _DONT_KNOW.search(said or ""):
        return False
    low = (said or "").lower()
    return bool(_BARE_COUNT.search(low) or _DENIAL.search(low))


def _answers_hazards(said: str) -> bool:
    """Is this a real answer to "is there anything dangerous there right now?"

    That question is a yes/no one, so "हाँ" and "नहीं" answer it completely — and a caller
    who names the danger and nothing else ("पेट्रोल", "आग") has answered it better than one
    who says yes. The named-danger test is `extract_v2._reported_hazards`, the SAME table
    that decides whether a fire engine rolls: a second list of dangerous things maintained
    here would drift from that one, and the drift would be silent.
    """
    if _DONT_KNOW.search(said or ""):
        return False
    low = (said or "").lower()
    if _AFFIRM.search(low) or _DENIAL.search(low):
        return True
    try:
        import extract_v2
        # Framed as the caller's line: `_reported_hazards` reads the caller's turns only,
        # and an untagged line is kept, but tagging it is what that function expects.
        return bool(extract_v2._reported_hazards(f"CALLER: {said}"))
    except Exception:                          # noqa: BLE001 - never break the call
        return False


def _known_hazards(ex: dict, asked: set, transcript: str = "") -> bool:
    """Hazards are derived from type, so they're never "missing" in the schema sense.

    Ask once for the types where an unseen hazard changes the response — and once the
    caller has ANSWERED, this is settled, which is what the transcript argument is for.

    Without that, a crash or a fire reported `hazards` outstanding forever, however good the
    answer. `next_slot` did not re-ask (the slot is spent), but `handoff.assess` rule 5 asks
    the planner the same question with an EMPTY asked-set, saw a fact still missing and no
    question left that would get it, and ruled the call `stalled`. So every accident the
    agent handled perfectly — asked about danger, told "हाँ पेट्रोल", rolled the fire engine
    for it — still closed with "I am also connecting you to an operator". A transfer on a
    completed call is not free: it is the AI handing back work it had finished, which is the
    whole claim of Stage 2 being quietly given away.
    """
    if str(ex.get("type") or "").lower() not in {"fire", "accident"}:
        return True
    return any(_answers_hazards(said) for said in answers_to("hazards", transcript))


def next_slot(ex: dict, transcript: str, asked: set[str]) -> str | None:
    """The next thing worth asking, or None when the agent has enough."""
    for slot in SLOTS:
        if slot in asked:
            continue
        if slot == "victims" and not _known_victims(ex, transcript):
            return slot
        # LOCATION IS DELIBERATELY NOT GIVEN THE ANSWER RELAXATION. A bare place name
        # already reaches this check on its own: `apply_answers` writes the answer straight
        # into `ex["location"]`, so "रोहिणी सेक्टर 7" or "Karol Bagh" with no sentence around
        # it is tested exactly as if the caller had volunteered it. And what it is tested
        # FOR must not soften — the question is not "did they say something", it is "can we
        # ROUTE a vehicle there". An answer the geo-engine cannot place is still an answer
        # the agent has to ask again, because the alternative is an ambulance sent to a
        # guess. See `_known_location`, and the "Carol Bogg" incident it documents.
        if slot == "location" and not _known_location(ex):
            return slot
        if slot == "hazards" and not _known_hazards(ex, asked, transcript):
            return slot
    return None


def question_for(slot: str, hindi: bool = False) -> str:
    """The question to put to the caller, in the caller's own language.

    Defaults to English so every existing caller — and every test written against them —
    behaves exactly as before; Hindi is opt-in per call.
    """
    return (_QUESTIONS_HI if hindi else _QUESTIONS)[slot]


def apply_answers(ex: dict, qa: list) -> dict:
    """A direct answer to a direct question WINS for the field it answers.

    The agent asked "where exactly is this?" because Whisper had mangled "Karol Bagh" into
    "Carol Bogg". The caller answered "Ring Road near Karol Bagh metro station" — and the
    extractor kept "Carol Bogg", because the mangled version appears first in the transcript
    and the model latched onto it. The agent asked the right question, got the right answer,
    and threw it away.

    Free-text extraction is a guess over a whole conversation. An answer to a specific
    question is not a guess: the caller was asked X and said Y. So Y wins for X. This is
    deterministic on purpose — it is the mechanism that lets the dialogue actually CORRECT
    the transcript, which is the only reason to have a dialogue at all.
    """
    ex = dict(ex)
    for slot, answer in qa:
        answer = str(answer or "").strip()
        if not answer:
            continue
        if slot == "location":
            loc = re.sub(r"^(it'?s\s+|we'?re\s+|i'?m\s+|near|at|in|on|the)\s+", "",
                         answer, flags=re.I).strip(" .,")
            if loc and loc.lower() not in _GENERIC_PLACES:
                ex["location"] = loc
        elif slot == "victims":
            # NEVER let a failed parse LOWER the count. "Just my father, he is not
            # breathing" parsed to 0 and overwrote a correct 1 — a cardiac arrest with
            # zero casualties. Silence from the parser means "I could not read this",
            # not "nobody is hurt", and those must not be confused: under-counting
            # casualties under-dispatches, which is the direction that kills people.
            #
            # So the answer may RAISE the count, or zero it only when the caller
            # explicitly denied injury. Otherwise the prior extraction stands.
            try:
                import extract_v2
                if extract_v2._explicitly_no_injury(answer):
                    ex["victims"] = "0"
                    continue
                # Use the real parser — it knows that "my father, not breathing" is one
                # casualty and that two men with a knife are none.
                #
                # The answer is framed as harm before parsing, because the PARSER REQUIRES
                # A HARM CUE before it counts anybody, and the harm here was supplied by
                # the QUESTION ("how many people are hurt?"), not by the answer. Asked
                # that, a caller says "two people" — and bare, that parses to 0, because
                # "two people" on its own is a count of people, not of the wounded. That
                # guard is right in a transcript and wrong in an answer to this question,
                # so the question's own premise is restored before parsing.
                #
                # Denials are unaffected: they are caught by `_explicitly_no_injury` above,
                # and "nobody is hurt" still parses to 0 with or without the framing.
                said = int(extract_v2._parse_victims(None, f"{answer} are hurt") or 0)

                # ...and even framed as harm, that parser still needs the number to be
                # sitting next to a word it recognises as a PERSON, because in a transcript
                # a lone number is not a casualty count. In an ANSWER TO THIS QUESTION it is
                # the only thing it can be — we asked how many people are injured, and the
                # caller said "दो". So the count is also read here, from the answer alone.
                #
                # Measured against real answers the parser scored ZERO on: "दो", "2", "एक",
                # "बस दो" (just two), "करीब तीन" (about three), "तीन जने" (three people, in
                # a classifier no person-word list carries), "shayad do", "maybe two".
                #
                # It may only RAISE, exactly like everything else in this branch. If reading
                # the answer this way is ever wrong it over-counts casualties, and this file
                # has already picked its side of that: under-counting under-dispatches, and
                # that is the direction that kills people.
                terse = _answer_count(answer) or 0

                prior = int(re.sub(r"[^0-9]", "", str(ex.get("victims") or "0")) or 0)
                if max(said, terse, prior) > 0:
                    ex["victims"] = str(max(said, terse, prior))

                # A COUNT IN THIS ANSWER IS ALSO A STATEMENT THAT PEOPLE ARE INJURED, and
                # the two are not the same field. `injured` is derived by the extractor from
                # harm cues in the CALLER'S OWN WORDS, and a caller answering "दो" has not
                # used one — so a terse answer set victims=2 and left injured=False. The
                # ambulance gate in `session._units_for` reads `injured` when it is present:
                # on a crime call ("मेरा फोन छीन लिया" -> services=[police]) that is two
                # people the caller has just told us are hurt and NO ambulance. The safety
                # net that saved it on an accident — `services` already containing
                # "ambulance" — does not exist there.
                #
                # The harm was in the QUESTION, exactly as it was for the count, and the
                # same reasoning has to reach the same field. Only the ANSWER's own count
                # does this: a number the model guessed earlier (`prior`) is not the caller
                # saying anyone is hurt, and must not be laundered into a claim that they
                # did. Denials never get here — they returned at `_explicitly_no_injury`.
                if max(said, terse) > 0:
                    ex["injured"] = True
            except Exception:              # noqa: BLE001
                pass
    return ex


def transcript_for_extraction(original: str, qa: list) -> str:
    """The evidence — the CALLER's words only. The operator's questions are excluded.

    THIS IS NOT A TIDINESS RULE, IT IS A CORRECTNESS ONE. The hazard question reads "is
    there anything dangerous there right now — FIRE, SMOKE, a weapon, leaking fuel?" Append
    that to the transcript and feed the whole thing to the extractor, and the model reads
    the words the OPERATOR said as facts about the emergency: a road accident with a fuel
    leak came back as `type=fire`, which dropped the police unit and sent a fire engine.

    The call-taker's own question is not evidence about the incident. Only the caller's
    answers are. The question's INTENT is preserved through a neutral tag, so an elliptical
    answer ("three") still has the context that makes it mean three casualties — without
    smuggling the question's vocabulary in as fact.
    """
    lines = [original.strip()]
    for slot, answer in qa:
        tag = _ANSWER_TAG.get(slot, "Caller")
        lines.append(f"{tag}: {str(answer).strip()}")
    return "\n".join(lines)


def phrase(llm, slot: str, transcript: str) -> str:
    """Let the model phrase the question warmly — but never choose it.

    If the model returns something that isn't a question, or wanders, fall back to the
    template. A caller in distress needs a clear question, not a paraphrase gone wrong.
    """
    base = _QUESTIONS[slot]
    try:
        out = llm._request(
            f"You are a calm emergency call-taker. Ask the caller this, in ONE short "
            f"sentence, warmly and plainly. Do not add anything else.\n\n"
            f"Question: {base}", "")
        out = (out or "").strip().split("\n")[0].strip()
        if out.endswith("?") and 8 <= len(out) <= 140:
            return out
    except Exception:
        pass
    return base
