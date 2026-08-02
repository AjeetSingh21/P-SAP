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
    """
    t = (transcript or "").lower()
    if re.search(r"\b(no one|nobody|not hurt|no injuries|koi ghayal nahi)\b", t) or \
       re.search(r"कोई\s+(भी\s+)?(घायल|ज़ख्मी|जख्मी)?\s*नहीं", t):
        return True
    return bool(_VICTIMS.search(t))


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


def _known_hazards(ex: dict, asked: set) -> bool:
    # Hazards are derived from type, so they're never "missing" in the schema sense.
    # Ask once for the types where an unseen hazard changes the response.
    return str(ex.get("type") or "").lower() not in {"fire", "accident"}


def next_slot(ex: dict, transcript: str, asked: set[str]) -> str | None:
    """The next thing worth asking, or None when the agent has enough."""
    for slot in SLOTS:
        if slot in asked:
            continue
        if slot == "victims" and not _known_victims(ex, transcript):
            return slot
        if slot == "location" and not _known_location(ex):
            return slot
        if slot == "hazards" and not _known_hazards(ex, asked):
            return slot
    return None


def question_for(slot: str, hindi: bool = False) -> str:
    """The question to put to the caller, in the caller's own language.

    Defaults to English so every existing caller — and every test written against them —
    behaves exactly as before; Hindi is opt-in per call.
    """
    return (_QUESTIONS_HI if hindi else _QUESTIONS)[slot]


# What the caller's answer was ABOUT — neutral tags that carry the context of the question
# without carrying its words.
_ANSWER_TAG = {
    "victims": "Caller, asked about injuries",
    "location": "Caller, asked where it is",
    "hazards": "Caller, asked about dangers present",
}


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
                prior = int(re.sub(r"[^0-9]", "", str(ex.get("victims") or "0")) or 0)
                if max(said, prior) > 0:
                    ex["victims"] = str(max(said, prior))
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
