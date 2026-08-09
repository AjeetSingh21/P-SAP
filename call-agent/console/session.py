"""Per-call state, and the one function that runs a single turn of a live 112 call.

The chain here is the same one `mtp2_eval/pipeline_test.py` drives, in the same order,
with the same modules:

    asr.transcribe_wav        the caller's voice becomes words
    extract_v2                what happened, how bad, where, who is hurt
    question_planner          the next fact worth asking for, or None
    handoff                   does this call still belong to the AI
    dispatch_policy           how many units the incident warrants
    fleet_dispatcher          WHICH ambulance, from WHICH base, to WHICH hospital
    prearrival                what the receiving hospital is told

WHAT THIS FILE IS NOT ALLOWED TO DO
-----------------------------------
It does not decide anything. `question_planner` owns "has the agent got everything yet",
`dispatch_policy` owns how many vehicles, `fleet_dispatcher` owns which one and whether
the 30-minute chain closes. This file sequences them, times them, and reports what they
said. Every number that reaches the browser was computed by one of those modules; when a
module refuses to answer — the optimizer's build artifacts are missing, the location
cannot be matched to a zone — that refusal is passed through verbatim. **No placeholder
ETA, hospital or unit is ever invented here.**

A turn must never raise at the browser. Anything that goes wrong is caught, phrased in
plain English into `error`, and returned with the caller's words intact so the call can
continue.
"""
from __future__ import annotations

import json
import re
import sys
import time
import urllib.request
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
FRONTEND = HERE.parent / "frontend"
if str(FRONTEND) not in sys.path:
    sys.path.insert(0, str(FRONTEND))

import asr                                     # noqa: E402  local Whisper, no Streamlit
import dispatch_policy                         # noqa: E402
import extract_v2                              # noqa: E402
import fleet_dispatcher as fleet               # noqa: E402
import handoff                                 # noqa: E402
import prearrival                              # noqa: E402
import question_planner as qp                  # noqa: E402
import road_eta                                # noqa: E402  opt-in real road times

# The line the console opens every call with. Fixed wording — the spec's `/api/session`
# response quotes it exactly.
OPENING_LINE = "112, what is your emergency?"

# The project's local model. `gemma3:7b` is a legacy Ollama alias (it serves the 4B
# weights on Windows, the 1B on Mac) — `/api/health` checks for this exact tag because
# that is the tag every other part of the project asks for.
OLLAMA_HOST = "http://localhost:11434"
OLLAMA_MODEL = "gemma3:7b"


# ---------------------------------------------------------------------------
# The local model
# ---------------------------------------------------------------------------
def _ollama_json(prompt: str, system: str = "") -> str:
    """Ask the local model for JSON, and constrain it to actually produce JSON.

    Mirrors `frontend/streamlit_app.py:_ollama_request_json`, which cannot be imported
    here (importing that module runs `st.set_page_config` and pulls in the whole demo
    app). The two settings that matter, and why:

      * `format: "json"` — small local models otherwise emit unquoted enum values and
        ``` fences, which a strict parser rejects, leaving every field null.
      * `keep_alive: "30m"` — Ollama evicts an idle model after five minutes, and the
        next call then pays a full reload (7 s for the 1B, 16-31 s for the 4B on an 8 GB
        machine). An operator pausing between calls must not be charged a cold start.

    One retry, because a single slow constrained decode on a CPU-only model once killed a
    clean run at call 22 of 30. An emergency console must not fall over because a model
    took 35 seconds.
    """
    payload = json.dumps({
        "model": OLLAMA_MODEL, "prompt": prompt, "system": system,
        "options": {"temperature": 0.0},
        "format": "json", "stream": False, "keep_alive": "30m",
    }).encode()

    last: Exception | None = None
    for _attempt in (1, 2):
        try:
            req = urllib.request.Request(f"{OLLAMA_HOST}/api/generate", data=payload,
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=120) as resp:
                return json.loads(resp.read().decode()).get("response", "")
        except (TimeoutError, OSError) as exc:      # socket timeouts, refused, reset
            last = exc
    raise RuntimeError(
        f"The local model did not answer after two attempts ({last}). Is Ollama running? "
        f"Try: ollama run {OLLAMA_MODEL}")


def _extract(evidence: str) -> dict:
    """The real extractor: the v2 prompt, the local model, the v2 post-processing."""
    reply = _ollama_json(extract_v2.EXTRACTION_PROMPT_V2.format(conversation=evidence))
    raw = extract_v2.parse_json(reply)
    if not raw:
        # Fail loudly. `post_process` fills unknown fields with defaults, so an
        # unparseable reply would otherwise sail through as a confident, plausible,
        # entirely invented incident — the worst failure mode a dispatch system has.
        raise RuntimeError(
            f"The local model returned no usable JSON, so the incident could not be "
            f"read: {reply[:160]!r}")
    ex = extract_v2.post_process(raw, evidence)
    # Keep the model's own answer: it is what lets a clarifying answer be folded in by
    # re-deriving locally instead of paying for another model round-trip.
    ex["_raw"] = raw
    return ex


def _n(v) -> int:
    return int(re.sub(r"[^0-9]", "", str(v or "0")) or 0)


# ---------------------------------------------------------------------------
# How many units — counts from the learned policy, gates as the app applies them
# ---------------------------------------------------------------------------
def _units_for(ex: dict) -> dict:
    """WHETHER each service goes, and HOW MANY of it.

    The counts come from `dispatch_policy.units_for` — a table learned from real
    dispatches, never from the model, never linear in the casualty count.

    The GATES below mirror `frontend/streamlit_app.py:rule_based_dispatch` exactly. They
    are mirrored rather than imported because that module cannot be imported outside
    Streamlit, and they are load-bearing enough to be worth restating:

      * An ambulance goes where someone is HURT, not merely where someone had something
        happen to them. Gating on `victims > 0` sent an ambulance to every phone
        snatching, because a theft has a victim. `injured` is what the caller actually
        reported. But ABSENT IS NOT FALSE: several producers never set `injured` at all,
        and reading a missing key as "nobody is hurt" once returned ambulance=0 for a
        stabbing with two casualties. A missing field means "I cannot tell", and the safe
        answer to that is the one that sends the ambulance.
      * A gated-on service never dispatches zero vehicles. The learned table is keyed on
        incident TYPE, so it returns 0 fire engines for an `accident` — but a crash with
        petrol pouring out still needs one, and the hazard gate is what knows that.

    If the gates ever change in `streamlit_app.py`, they must change here too.
    """
    services = ex.get("services") or []
    if isinstance(services, str):
        services = [services]
    services = [str(s).lower() for s in services]
    itype = str(ex.get("type") or "").lower()
    sev = str(ex.get("severity") or "").lower()
    hazards = [str(h).lower() for h in (ex.get("hazards") or [])]
    victims = _n(ex.get("victims"))

    units = dispatch_policy.units_for(itype, sev, victims)

    def n(field: str, send: bool) -> int:
        return max(1, int(units[field])) if send else 0

    injured = ex.get("injured")
    hurt = (victims > 0) if injured is None else bool(injured)
    # POSITIVE knowledge that nobody is hurt. `injured is None` is the opposite — no injury
    # vocabulary for this script, nothing could have been detected — and must never withhold.
    known_uninjured = injured is not None and not bool(injured)
    fire_triggers = ("fire", "gas", "smoke", "explos", "burn", "fuel", "petrol", "diesel")
    return {
        # `"ambulance" in services` is derived from TYPE, so before this conjunct existed it
        # short-circuited `hurt` and the injury gate could only ever withhold from `crime`.
        # Measured: 110 of 158 no-injury FIRs got an ambulance anyway.
        "ambulance": n("ambulance", itype == "medical" or hurt
                       or ("ambulance" in services and not known_uninjured)),
        "police": n("pcr", "police" in services or itype == "crime"),
        "fire": n("fire_engine", itype == "fire"
                  or any(any(k in h for k in fire_triggers) for h in hazards)),
        # Provenance, so the console can say WHY a number is what it is.
        "why": units["why"],
        "learned_fields": units["learned_fields"],
    }


# ---------------------------------------------------------------------------
# Which ambulance, from where, to which hospital
# ---------------------------------------------------------------------------
def _add_road_times(out: dict, disp) -> None:
    """Attach REAL road times, per unit, when road routing is switched on.

    The modelled figures stay exactly where they are and keep their names. These are added
    ALONGSIDE them, under their own keys, because the two are not the same claim and the
    screen must not blur them:

        eta_min, total_min          the calibrated model — a straight line, a detour
                                    factor and a fitted speed, plus TURNOUT_MIN.
                                    Always present.
        road_eta_min                actual roads, when a router answered, plus the same
                                    TURNOUT_MIN so it is the same claim as eta_min.
        road_travel_min, road_km    the router's raw drive time and distance.
        road_hospital_min           scene -> hospital, likewise. No turnout: the vehicle
                                    mobilises once, at the start.

    Two coordinates per leg leave the machine when this is on, which is why it is off
    unless someone turns it on. A router that is slow or down returns None and nothing
    happens: the modelled numbers were computed already and are what gets shown.

    NOT live traffic. OSRM answers from a fixed speed profile, so this knows the roads and
    not the jam on them right now. That distinction is carried through to the UI label
    rather than being quietly rounded off into "ETA".

    The legs themselves are computed in `fleet_dispatcher.unit_road_times`, not here. They
    used to be computed here and were about to be copied into `streamlit_app.py` as a third
    hand-mirrored pair — which is exactly how the injury gate came to exist in one file and
    not the other. One implementation, two callers.

    PER UNIT, and that is the whole point of the list. A dispatch routinely draws from
    several stations, and the first version of this attached the LEAD's drive time to the
    response with no unit attached to it. The moment more than one ambulance is shown, that
    single number sits beside a vehicle leaving a different garage and reads as measured.

        out["assignment"]   the lead, unchanged — every existing reader keeps working
        out["assignments"]  one entry per ambulance, each with its own road figures
    """
    try:
        fd = fleet.get_dispatcher()
        per_unit = fd.unit_road_times(disp)
    except Exception:                                  # noqa: BLE001
        return
    out["assignments"] = [
        {"unit_id": a.unit, "base": a.base_name, "eta_min": round(a.eta_min, 1),
         "within_budget": bool(a.within_budget), **road}
        for a, road in zip(disp.assignments, per_unit)
    ]
    # The lead's road fields stay on `assignment` too. `app.js` reads them there, and the
    # spoken closing line is built from that dict — moving them would be a silent API break
    # for one cosmetic gain.
    if per_unit and isinstance(out.get("assignment"), dict):
        out["assignment"].update(per_unit[0])


def _dispatch(ex: dict, units: dict) -> tuple[dict, bool]:
    """The optimizer's answer, or an honest account of why there isn't one.

    Returns (dispatch_dict, needs_location_confirmation).
    """
    out = {"available": False, "units": {k: units[k] for k in ("ambulance", "police", "fire")},
           "assignment": None, "prearrival": None, "reason": None}

    ok, why = fleet.check_requirements()
    if not ok:
        # The module refuses to invent a fallback, and that refusal has to stay visible.
        out["reason"] = why
        return out, False
    out["available"] = True

    if units["ambulance"] <= 0:
        out["reason"] = ("No ambulance is required for this incident, so none was "
                         "requested from the optimizer.")
        return out, False

    location = str(ex.get("location") or "")
    disp = fleet.get_dispatcher().dispatch_for(location, units["ambulance"])
    if disp is None:
        out["reason"] = (f"The optimizer could not match {location or 'the location'!r} to "
                         f"any zone it knows, so no vehicle was assigned.")
        return out, True
    if not disp.assignments:
        out["reason"] = (f"No ambulance is available for {disp.zone.name} — the optimizer "
                         f"has none it can send. Escalate to mutual aid.")
        return out, disp.needs_confirmation

    lead = disp.lead
    out["assignment"] = {
        "unit_id": lead.unit,
        "base": lead.base_name,
        "eta_min": round(lead.eta_min, 1),
        "hospital": disp.hospital_name,
        "chain_closes": bool(disp.meets_standard),
        "total_min": round(disp.total_min, 1),
    }
    _add_road_times(out, disp)
    # Every fact in the summary is INJECTED from the Dispatch object above, never authored
    # by a model — a hallucinated ETA is structurally impossible.
    out["prearrival"] = prearrival.template(prearrival.facts(ex, disp))

    notes = []
    if disp.needs_confirmation:
        # An ambulance sent to a guessed address is worse than one held for two seconds.
        notes.append(f"The location matched zone {disp.zone.name} at only "
                     f"{disp.zone.score:.2f} confidence — an operator must confirm the "
                     f"zone before this is acted on.")
    if disp.shortfall:
        notes.append(f"{disp.shortfall} of the {units['ambulance']} ambulances the policy "
                     f"asked for could not be found.")
    if not disp.meets_standard:
        notes.append(f"The 30-minute chain does NOT close: {disp.total_min:.1f} min total.")
    if not disp.hospital_can_receive:
        ed = (f" Nearest emergency-capable hospital is {disp.ed_name} "
              f"({disp.ed_min:.1f} min)." if disp.ed_name else "")
        notes.append(f"{disp.hospital_name} is the nearest hospital but carries no "
                     f"emergency tag in the build data.{ed}")
    out["reason"] = " ".join(notes) or None
    return out, disp.needs_confirmation


# ---------------------------------------------------------------------------
# Per-call state
# ---------------------------------------------------------------------------
@dataclass
class Session:
    """Everything one live call knows about itself."""

    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    base: str | None = None                 # the caller's opening words
    qa: list = field(default_factory=list)  # [(slot_or_None, what the caller said)]
    asks: dict = field(default_factory=dict)    # slot -> times it has been put to the caller
    unusable: set = field(default_factory=set)  # slots whose last answer changed nothing
    pending_slot: str | None = None         # the slot the last question was about
    extracted: dict | None = None
    raw: dict | None = None                 # the model's own reading, for cheap re-derivation
    needs_location_confirmation: bool = False
    turns: int = 0
    done: bool = False
    started: float = field(default_factory=time.time)

    def evidence(self) -> str:
        """The caller's words only — the operator's questions are deliberately excluded.

        See `question_planner.transcript_for_extraction`: appending the hazard question
        ("...fire, smoke, a weapon, leaking fuel?") to the transcript made the extractor
        read the OPERATOR's words as facts, and a road accident came back as `type=fire`.
        """
        if self.base is None:
            return ""
        return qp.transcript_for_extraction(self.base, list(self.qa))


SESSIONS: dict[str, Session] = {}


def new_session() -> Session:
    s = Session()
    SESSIONS[s.id] = s
    return s


def get_session(session_id: str) -> Session | None:
    return SESSIONS.get(session_id)


# ---------------------------------------------------------------------------
# One turn
# ---------------------------------------------------------------------------
@contextmanager
def _stage(stages: list, name: str):
    t0 = time.perf_counter()
    try:
        yield
    finally:
        stages.append({"name": name, "ms": int(round((time.perf_counter() - t0) * 1000))})


# ---------------------------------------------------------------------------
# How long a question stays open
# ---------------------------------------------------------------------------
# `question_planner` asks each fact AT MOST ONCE, and that rule is load-bearing: left to
# pick its own agenda the model asked for the caller's address FOUR TIMES IN A ROW and
# never once asked whether anyone was hurt. `next_slot` enforces it by skipping every slot
# handed to it in `asked` — so whatever this file puts in that set, the caller is never
# asked about again, and nothing downstream can put the question back.
#
# The bug that costs an ambulance was what "asked" meant here: the QUESTION. The agent
# asked where the incident was, the caller said "a shop", `question_planner` refused it —
# you cannot route a vehicle to a generic noun — and the slot was spent anyway. The call
# then ran all the way to dispatch with no routable location, which in this domain is an
# ambulance with nowhere to go.
#
# So a question is spent by an ANSWER, not by having been asked, and an answer that moved
# nothing did not answer it. Two limits keep the exception from becoming the loop the
# at-most-once rule exists to kill:
#
#   * ONE re-ask per fact. The second ask is the confirmation a human call-taker makes when
#     they did not catch an address. There is no third: a caller who genuinely cannot name
#     where they are is not helped by being asked again — they are trapped, and the call is
#     burning turns on the one thing this caller cannot give.
#   * ...and only while the call is still inside the question budget `handoff` already
#     publishes. Four questions is that module's own line for "this is not converging"; a
#     re-ask policy that quietly doubled it would move a safety threshold without saying
#     so, and the two files would then disagree about when a human is needed.
#
# A fact that runs out of asks stays UNKNOWN rather than blank-but-accepted, and every
# stage downstream is told so: `next_slot` moves on, `handoff` sees a fact the planner can
# no longer get and transfers the call ("stalled"), `_dispatch` passes through the
# optimizer's own refusal to match a zone, and `_closing_line` says out loud what the agent
# never got. Nothing pretends to a location it does not have.
MAX_ASKS_PER_SLOT = 2

# Said before a question that is being put a SECOND time. An identical sentence twice is
# exactly what a caller in distress hears as a machine stuck in a loop — and hangs up on.
# Naming the reason tells them the repeat is deliberate, and that a different answer is
# what is wanted.
REASK_PREFIX = "Sorry, I could not use that."
REASK_PREFIX_HI = "माफ़ कीजिए, वह मुझे समझ नहीं आया।"

# The askable facts in words a caller would use, for the sentence that has to admit the
# agent finished the call without one of them.
_PLAIN_NAME = {
    "victims": "how many people are hurt",
    "location": "where this is",
    "hazards": "what dangers are there",
}

_PLAIN_NAME_HI = {
    "victims": "कितने लोग घायल हैं",
    "location": "यह जगह कहाँ है",
    "hazards": "वहाँ क्या ख़तरा है",
}


def _answer_landed(before: dict, after: dict) -> bool:
    """Did the answer to a question actually move the fact it was asked about?

    `known` belongs to `question_planner` and is asked of it, never recomputed here — but
    on its own it is the wrong test for "was that answer any use". `_known_hazards` is a
    lookup on the incident TYPE: for a crash it is False before the caller speaks and False
    after, however good the answer, because hazards are not a fact the planner expects a
    caller to settle. Re-asking on `known` alone would put the hazard question to a caller
    who had just answered it — the badgering the at-most-once rule exists to prevent, back
    by another route.

    What an unusable answer actually looks like is this: every stage downstream threw it
    away. `apply_answers` refused "a shop" as a non-place, the extractor derived nothing new
    from it, and the field is exactly what it was before the caller spoke. Nothing about the
    incident changed because they answered — so the question they were asked is still
    outstanding, and asking it again is not repetition, it is the first real attempt.
    """
    if after.get("known"):
        return True
    return after.get("value") != before.get("value")


# LOCATION IS THE EXCEPTION, AND IT HAS TO BE.
#
# For every other slot, "the field changed" is decent evidence the answer was heard. For
# location it is not evidence of anything, because the field accepts any string. On a live
# call Whisper hallucinated "Good evening, everyone." out of unparseable audio; that
# changed `location` from empty to "Good evening, everyone", so the answer counted as
# landed, the slot was closed, and the console DISPATCHED AN AMBULANCE TO IT — four
# minutes from Kashmere Gate, to an address that does not exist.
#
# `_known_location` already applies the only test that means anything here: can the
# geo-engine actually ROUTE a vehicle there? So for this one slot, that is what "landed"
# has to mean. A location that changed but cannot be routed is not an answer, and the
# caller gets asked again — which is exactly what a human call-taker does with an address
# they did not catch.
_LANDED_REQUIRES_KNOWN = {"location"}


def _answer_landed_for(slot: str, before: dict, after: dict) -> bool:
    if slot in _LANDED_REQUIRES_KNOWN:
        return bool(after.get("known"))
    return _answer_landed(before, after)


def _closed_slots(sess: Session) -> set[str]:
    """The set handed to `next_slot`: every slot the agent must not raise again.

    Asked once closes a slot by default — the original guarantee, unchanged. A slot re-opens
    only while all three of these hold: its answer landed nowhere, it has asks left, and the
    call still has question budget. That is the whole re-ask policy, in one place.
    """
    within_budget = sum(sess.asks.values()) < handoff.MAX_QUESTIONS
    return {slot for slot, n in sess.asks.items()
            if not (slot in sess.unusable and n < MAX_ASKS_PER_SLOT and within_budget)}


def _slot_states(ex: dict, evidence: str, asked: set, unusable: set = frozenset()) -> dict:
    """known / asked / value for each of the three askable slots.

    `known` is asked of `question_planner` itself rather than recomputed here. Marking
    every OTHER slot as already-asked leaves the planner considering exactly one, so its
    answer for that slot is its own — including the part that matters most, that a
    location only counts as known when the geo-engine can actually route a vehicle to it.
    Two definitions of "known" is precisely how this drifts.
    """
    out = {}
    for s in qp.SLOTS:
        others = set(qp.SLOTS) - {s}
        value = ex.get(s)
        if isinstance(value, str) and not value.strip():
            value = None
        if isinstance(value, (list, tuple)) and not value:
            value = None
        known = qp.next_slot(ex, evidence, others) is None

        # `_known_hazards` USED TO BE a lookup on incident TYPE and nothing else — for a
        # crash or a fire it answered False before the caller spoke and False afterwards,
        # however good the answer. That was right for deciding whether to ASK (ask once, for
        # the types where an unseen hazard changes the response) and wrong for reporting what
        # the agent HAS: the panel showed HAZARDS · MISSING beside a dispatch card that had
        # just rolled a fire engine for the fuel leak the caller reported. Two different
        # questions were being answered by one flag.
        #
        # The planner now reads the caller's ANSWER to that question, so "हाँ पेट्रोल" or a
        # plain "नहीं" settles it at the source and this line no longer fires for them. What
        # is left is the case the planner still cannot classify — a caller who answers the
        # danger question in words no hazard table carries ("गाड़ी का शीशा टूट गया है"). They
        # have answered; the panel must not call the fact missing, and the agent must not put
        # the question to them twice. Asking is still the planner's call; this is only the
        # display, and here the honest test is whether the caller was asked and gave
        # something usable.
        if s == "hazards" and not known and s in asked and s not in unusable:
            known = True

        out[s] = {
            "known": known,
            "asked": s in asked,
            "value": list(value) if isinstance(value, (list, tuple)) else value,
        }
    return out


def _incident(ex: dict) -> dict:
    """The six fields the HTTP contract publishes. `_raw` and friends stay internal."""
    return {
        "type": ex.get("type"),
        "severity": ex.get("severity"),
        "victims": ex.get("victims"),
        "location": ex.get("location"),
        "hazards": list(ex.get("hazards") or []),
        "services": list(ex.get("services") or []),
    }


def _eta_phrase(eta_min: float) -> str:
    """How long until it reaches you, said the way a person would.

    A base inside the caller's own zone computes an ETA of 0.0, and "about 0 minutes to
    you" is the sentence that loses an operator's trust in the whole system — it reads as
    a broken field, not as good news. The number itself is correct and stays on the card;
    this is only how it is SAID. Rounding is deliberate too: an emergency ETA quoted to a
    tenth of a minute is false precision.
    """
    if eta_min < 1:
        return "it should reach you within a minute"
    if eta_min < 2:
        return "about a minute to you"
    return f"about {eta_min:.0f} minutes to you"


def _eta_phrase_hi(eta_min: float) -> str:
    if eta_min < 1:
        return "एक मिनट के अंदर आप तक पहुँच जाएगी"
    if eta_min < 2:
        return "लगभग एक मिनट में आप तक पहुँचेगी"
    return f"आप तक लगभग {eta_min:.0f} मिनट में पहुँचेगी"


def _closing_line_hi(dispatch: dict, never_answered: list) -> str:
    """The closing line for a Hindi caller. Same facts, same honesty, their language.

    Kept as its own function rather than a table of fragments: the English version bends
    its sentence depending on what is missing, and a caller being told a vehicle is on the
    way deserves better than a phrasebook stitched together mid-emergency. Every number
    here still comes from the optimizer's Dispatch object, never from a model.
    """
    a = dispatch.get("assignment")
    if a:
        line = (f"मदद भेज दी गई है। यूनिट {a['unit_id']} {a['base']} से अभी निकल रही है — "
                f"{_eta_phrase_hi(a['eta_min'])}। मरीज़ को "
                f"{a['hospital']} ले जाया जाएगा।")
        if not a["chain_closes"]:
            line += " ध्यान दीजिए, पूरा सफ़र तीस मिनट के मानक से ज़्यादा है।"
        return line + " उनके साथ रहिए और कुछ भी बदले तो दोबारा कॉल कीजिए।"
    reason = dispatch.get("reason") or ""
    missing = " और ".join(_PLAIN_NAME_HI.get(s, s) for s in never_answered)
    if missing:
        return (f"इस कॉल में मुझे {missing} पता नहीं चल पाया, इसलिए मैं इसे ख़ुद पूरा नहीं कर "
                f"सकता। {reason}").strip()
    if not dispatch.get("available"):
        return ("मेरे पास पूरी जानकारी है, लेकिन यह मशीन अभी गाड़ी तय नहीं कर सकती, "
                "इसलिए एक ऑपरेटर यह करेगा। " + reason)
    return "मेरे पास पूरी जानकारी है। " + reason


def _closing_line(dispatch: dict, never_answered: list) -> str:
    """What the agent says once it has everything — or once it has run out of asks.

    Only computed numbers appear here, and now only facts the agent actually holds. A call
    that gave up on the location must not open with "I have everything I need": that is the
    sentence an operator scanning the card reads as "nothing outstanding", and the one thing
    outstanding is where to send the vehicle. `_dispatch` is already honest about having no
    zone to route to; this is the same honesty in the words the caller hears.
    """
    a = dispatch.get("assignment")
    if a:
        line = (f"Help is on the way. Unit {a['unit_id']} is leaving {a['base']} now — "
                f"{_eta_phrase(a['eta_min'])}. The patient will be taken to "
                f"{a['hospital']}.")
        if not a["chain_closes"]:
            line += (" Be aware the full journey is over the thirty-minute standard.")
        return line + " Stay with them and call back if anything changes."
    reason = dispatch.get("reason") or ""
    missing = " and ".join(_PLAIN_NAME.get(s, s) for s in never_answered)
    if missing:
        return (f"I could not get {missing} from this call, so I cannot finish it myself. "
                + reason).strip()
    if not dispatch.get("available"):
        return ("I have everything I need, but this machine cannot assign a vehicle right "
                "now, so an operator will do it. " + reason)
    return "I have everything I need. " + reason


def run_turn(sess: Session, *, text: str | None = None, audio: bytes | None = None) -> dict:
    """Run one full turn and return the TurnResult the HTTP contract describes.

    `audio` is a WAV from the browser; `text` is the typed fallback. Exactly one is used.
    """
    stages: list = []
    heard = (text or "").strip()
    result = {
        "session_id": sess.id,
        "transcript": heard,
        "full_transcript": sess.evidence(),
        "incident": _incident(sess.extracted or {}),
        "slots": _slot_states(sess.extracted or {}, sess.evidence(), set(sess.asks), sess.unusable),
        "agent_says": "",
        "asked_slot": None,
        "done": sess.done,
        "handoff": {"triggered": False, "reason": None},
        "dispatch": None,
        "stages": stages,
        "error": None,
    }

    try:
        # -- 1. the caller speaks -------------------------------------------
        if audio is not None:
            with _stage(stages, "asr"):
                heard = asr.transcribe_wav(audio).strip()
            result["transcript"] = heard

        if not heard:
            result["agent_says"] = _repeat_line(sess, "I did not hear anything there.")
            return result

        # Whisper hallucinates "Thank you." out of silence and room noise. Treating that
        # as the caller speaking would poison the transcript and, worse, consume the
        # question the agent is waiting on an answer to. Drop it and ask again.
        #
        # But tell it whether an answer is EXPECTED. The filter's three-word floor is
        # right for unprompted audio and exactly wrong for an answer: the agent asked
        # "how many people are injured?", the caller said "two", Whisper transcribed it
        # perfectly as "2", and a one-word transcript was thrown away as a hallucination
        # before the planner ever saw it — so the agent answered a correct answer with
        # "Sorry, I could not make that out" and asked again. `sess.pending_slot` is the
        # agent's own record that it is waiting, and it is the difference between a
        # too-short clip and a short answer.
        if audio is not None and asr.is_junk_transcript(
                heard, expecting_answer=sess.pending_slot is not None):
            # The junk turn itself is unreadable, so the language comes from what the
            # caller has already said — a Hindi caller must not be dropped into English
            # by the one turn the agent failed to hear.
            result["agent_says"] = _repeat_line(
                sess, "माफ़ कीजिए, मैं वह सुन नहीं पाया।"
                if qp.caller_speaks_hindi(sess.evidence())
                else "Sorry, I could not make that out.")
            return result

        # -- 2. record it ---------------------------------------------------
        answered = sess.pending_slot
        # What the answer is about to be measured against. Taken BEFORE it joins the
        # evidence, because "did anything change because they answered" is the whole test
        # of whether the question they were asked has actually been answered.
        was = ({} if answered is None else
               _slot_states(sess.extracted or {}, sess.evidence(), set(sess.asks), sess.unusable))
        if sess.base is None:
            sess.base = heard
        else:
            sess.qa.append((answered, heard))
        sess.pending_slot = None
        sess.turns += 1
        evidence = sess.evidence()
        result["full_transcript"] = evidence

        # -- 3. extract -----------------------------------------------------
        with _stage(stages, "extract"):
            if sess.raw is None or answered is None:
                # New, unsolicited information: the model has to read it.
                ex = _extract(evidence)
                sess.raw = ex.get("_raw")
            else:
                # An ANSWER to a question the agent asked. Do not re-run the model:
                # everything an answer can change is re-derived from the transcript in
                # `post_process` (type, severity, hazards, victims, emotion, injured), so
                # a round-trip would cost ~15 s of dead air to be told the same thing —
                # and a caller who thinks the line has gone dead hangs up and redials.
                ex = extract_v2.post_process(sess.raw, evidence)
                ex["_raw"] = sess.raw
                # The stored reading predates this answer, so its victim count is STALE,
                # and `_parse_victims` treats a model-supplied number as a floor. Re-derive
                # from the transcript and keep the HIGHER. Raising a casualty count
                # over-dispatches; lowering one under-dispatches, and those are not
                # symmetric.
                fresh = extract_v2._parse_victims(None, evidence)
                if _n(fresh) > _n(ex.get("victims")):
                    ex["victims"] = str(_n(fresh))
            # A direct answer to a direct question wins for the field it answers.
            ex = qp.apply_answers(ex, [(s, a) for s, a in sess.qa if s])
            sess.extracted = ex
        result["incident"] = _incident(ex)

        # -- 3b. was that answer any use? -----------------------------------
        # A question the caller has now answered is closed. One they answered with something
        # that left the incident untouched is not, and re-opening it here is what keeps the
        # call from reaching dispatch with a location no vehicle can be sent to.
        if answered is not None:
            now = _slot_states(ex, evidence, set(sess.asks), sess.unusable)
            if _answer_landed_for(answered, was.get(answered) or {},
                                  now.get(answered) or {}):
                sess.unusable.discard(answered)
            else:
                sess.unusable.add(answered)

        closed_before = _closed_slots(sess)

        # -- 4. what is still missing ---------------------------------------
        with _stage(stages, "plan"):
            slot = qp.next_slot(ex, evidence, closed_before)

        # -- 5. does this call still belong to the AI? -----------------------
        with _stage(stages, "handoff"):
            decision = handoff.assess(
                ex, evidence,
                # The CLOSED slots, not every slot ever asked. `handoff` rule 5 turns on
                # whether the planner still has a question that would get the missing fact,
                # and it must be looking at the same agenda the planner is: told that a
                # re-openable slot was already asked, it would rule the call stalled at the
                # exact moment the agent is about to ask the question that unstalls it — and
                # the transfer branch below swallows that question instead of asking it.
                asked=closed_before,
                needs_location_confirmation=sess.needs_location_confirmation,
            )
        result["handoff"] = {"triggered": bool(decision.transfer),
                             "reason": decision.reason if decision.transfer else None}

        # A transfer while the agent still has questions ends the AI's part of the call:
        # asking one more thing is exactly what the caller has already told us is failing
        # them. When the planner has nothing left to ask, the turn still completes — the
        # handoff is reported, but an ambulance does not wait on a human to press a key.
        if decision.transfer and slot is not None:
            result["agent_says"] = ("Let me put you through to a human operator now — "
                                    "stay on the line.")
            result["slots"] = _slot_states(ex, evidence, set(sess.asks), sess.unusable)
            return result

        # -- 6. ask, or dispatch --------------------------------------------
        if slot is not None:
            sess.asks[slot] = sess.asks.get(slot, 0) + 1
            sess.pending_slot = slot
            result["asked_slot"] = slot
            hi = qp.caller_speaks_hindi(sess.evidence())
            result["agent_says"] = qp.question_for(slot, hindi=hi)
            if sess.asks[slot] > 1:
                result["agent_says"] = f"{REASK_PREFIX_HI if hi else REASK_PREFIX} {result['agent_says']}"
        else:
            sess.done = True
            result["done"] = True
            units = _units_for(ex)
            with _stage(stages, "dispatch"):
                dispatch, needs_confirm = _dispatch(ex, units)
            sess.needs_location_confirmation = needs_confirm
            result["dispatch"] = dispatch
            # What the caller was asked for and never usefully gave — filtered through the
            # planner one last time, since a later turn can settle a fact nobody answered
            # directly, and the closing line must not claim to be missing something the
            # agent has.
            final = _slot_states(ex, evidence, set(sess.asks), sess.unusable)
            hi = qp.caller_speaks_hindi(sess.evidence())
            never = [s for s in qp.SLOTS
                     if s in sess.unusable and not final[s]["known"]]
            result["agent_says"] = (_closing_line_hi if hi else _closing_line)(dispatch, never)
            if decision.transfer:
                result["agent_says"] += (" मैं आपको एक ऑपरेटर से भी जोड़ रहा हूँ।" if hi
                                         else " I am also connecting you to an operator.")

        result["slots"] = _slot_states(ex, evidence, set(sess.asks), sess.unusable)
        return result

    except Exception as exc:                                   # noqa: BLE001
        # A failed turn never throws to the browser. The caller's words are kept, the UI
        # shows what went wrong, and the call carries on.
        result["error"] = f"{type(exc).__name__}: {exc}"
        result["full_transcript"] = sess.evidence()
        if not result["agent_says"]:
            try:
                hi = qp.caller_speaks_hindi(sess.evidence())
            except Exception:                                  # noqa: BLE001
                hi = False          # the handler must not be the thing that raises
            result["agent_says"] = ("माफ़ कीजिए — मेरी तरफ़ से कुछ गड़बड़ हो गई। "
                                    "कृपया दोबारा कहिए।" if hi else
                                    "Sorry — something went wrong on my side. "
                                    "Please say that again.")
        return result


def _repeat_line(sess: Session, prefix: str) -> str:
    """Nothing usable arrived. Re-ask the outstanding question rather than move on."""
    if sess.pending_slot:
        return f"{prefix} {qp.question_for(sess.pending_slot)}"
    if sess.base is None:
        return f"{prefix} {OPENING_LINE}"
    return f"{prefix} Please say that again."
