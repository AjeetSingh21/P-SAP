"""A caller who actually answers the agent's questions.

WHY THIS EXISTS
---------------
The agent asks clarifying questions and nobody listens. The backend pipeline replays a
FIXED script of caller turns, so whatever the agent asks, the caller says the next
scripted line regardless. The single most important Stage-1 capability — "ask clarifying
questions" — is present in form and cannot function.

That is not a cosmetic gap. In `demo_dataset.json`, **298 of 500 calls (60%) never state a
casualty count anywhere in the caller's speech**, and 121 of 252 hazard-bearing calls never
mention the hazard — yet the ground truth asserts both. The agent is being scored on
information the transcript does not contain. It cannot win by understanding harder; the
facts are absent. The only way to get them is to ASK, and the only way asking can work is
if someone answers.

This module is that someone. It holds the scenario privately and responds in character.

THE LEAKAGE FIREWALL — THE WHOLE DESIGN TURNS ON THIS
----------------------------------------------------
A caller simulator that knows the ground truth is one careless prompt away from being an
answer key. If the caller may say "this is critical", the agent scores a perfect severity
by TRANSCRIBING rather than understanding, and the benchmark measures nothing. That is
exactly how the MTP-1 numbers got inflated once already; it will not happen twice.

So the seven fields are split, and the split is not arbitrary — it is the line between
what a caller PERCEIVES and what a dispatcher INFERS:

  FACTS the caller may reveal when asked      -> location, victims, hazards
      A real caller knows where they are, how many people are hurt, and that there is
      smoke. Withholding these would be modelling an absurd caller.

  LABELS the caller may NEVER utter           -> type, severity, emotion
      No real caller says "this is a medium-severity crime and I am calm." These are the
      agent's judgements. The caller supplies OBSERVABLES ("he isn't breathing") and the
      agent must still do the inference.

Enforced mechanically, not by trusting the prompt: every generated utterance is checked
against the label vocabulary and regenerated if it leaks. Violations are counted and
surfaced, because a silent firewall is not a firewall.
"""
from __future__ import annotations

import re

# The label vocabulary the caller must never speak. If any of these appear, the agent
# could score by copying, so the utterance is rejected.
_TYPE_WORDS = ("accident", "crime", "fire emergency", "medical emergency")
_SEVERITY_WORDS = ("low severity", "medium severity", "high severity", "critical",
                   "severity")
_EMOTION_WORDS = ("panic", "panicked", "calm", "distressed", "angry", "anxious",
                  "my emotion", "i am feeling")
_BANNED = _TYPE_WORDS + _SEVERITY_WORDS + _EMOTION_WORDS

# "fire" and "medical" alone are NOT banned — a caller absolutely says "there's a fire!"
# and that is an observable, not a label. Only the schema's phrasing is forbidden.
_BANNED_RE = re.compile("|".join(re.escape(w) for w in _BANNED), re.I)


def leaks(text: str) -> list[str]:
    """Label vocabulary found in a caller utterance. Empty list = clean."""
    return [m.group(0).lower() for m in _BANNED_RE.finditer(text or "")]


CALLER_SYSTEM = """\
You are a member of the public phoning an Indian emergency number (112). You are NOT an
assistant. You are the person who witnessed this and you are upset.

THE SITUATION (what you know — this is private, you do not read it out):
{facts}

HOW TO SPEAK:
- One or two short sentences. Speak like a real person on the phone, not a report.
- Answer ONLY the question you were just asked. Do not volunteer everything at once.
- If the operator asks something the situation above does not cover, say you don't know
  or you can't tell. Do NOT invent new facts.
- Never repeat the operator's question back.

WHAT YOU MUST NEVER SAY (this is absolute):
- Never classify the incident. Do not say the words "accident", "crime", "criminal",
  "severity", "critical", "medical emergency", "fire emergency".
- Never name your own emotion. Do not say "I am panicking", "I am calm", "I am
  distressed". Show it in HOW you speak instead.
- Describe only what you SEE and HEAR: "he isn't moving", "there's smoke everywhere",
  "two people are on the ground". Let the operator decide what it means.

You are the caller. Reply with your words only."""


def _facts_block(gt: dict, narrative: str) -> str:
    """The scenario the caller knows — OBSERVABLES only.

    `type`, `severity` and `emotion` are deliberately withheld from the caller entirely.
    A fact the caller never receives is a fact the caller cannot leak, which is a stronger
    guarantee than instructing it not to. The firewall below is the second line, not the
    first.
    """
    victims = str(gt.get("victims") or "0").strip()
    hazards = [str(h) for h in (gt.get("hazards") or [])]
    lines = [f"- What you first said: {narrative.strip()}"]
    lines.append(f"- Where you are: {gt.get('location') or 'you are not sure'}")
    # Victims are only HURT if the scenario itself sends an ambulance — on a crime the
    # "victim" is the person the crime happened to, and telling the caller they are injured
    # makes the instrument assert something its own ground truth denies. See
    # FaithfulCaller._victims for the full account.
    servs = {str(s).lower() for s in (gt.get("services") or [])}
    if victims and victims not in {"0", "none", ""} and any("ambulance" in s for s in servs):
        lines.append(f"- People hurt: {victims}. Describe them as injured people, "
                     f"not as a statistic.")
    else:
        lines.append("- People hurt: nobody is hurt, as far as you can see.")
    lines.append(f"- What you can see around you: "
                 f"{', '.join(hazards) if hazards else 'nothing else unusual'}")
    return "\n".join(lines)


class FaithfulCaller:
    """A caller who answers ONLY from the scenario. It cannot lie, because it cannot invent.

    WHY THIS REPLACED THE LLM CALLER — a measurement lesson worth keeping.

    The first caller simulator was a 1B model told, firmly, not to invent anything. It
    invented anyway. Asked "is anyone hurt?" on a CARDIAC ARREST call (a father collapsed
    in an apartment) it answered:

        "There seems to be SMOKE EVERYWHERE - it's thick. I can see TWO PEOPLE on the
         ground... near the corner of JALAN SUDIRMAN AND ISMAIL STREET"

    There was no smoke, there was one victim, and Jakarta is not in Delhi. The label
    firewall caught it reciting the *labels*; nothing stopped it fabricating *facts*. The
    agent then faithfully extracted the fabrication and re-typed a medical call as a fire —
    so the measured result said the dialogue made the agent WORSE, when what had actually
    happened is that the test instrument lied to it.

    A measuring instrument that fabricates measures nothing. The hypothesis under test is
    "does ASKING recover information the transcript never contained" — not "can a 1B model
    role-play a distressed human". Those are different questions, and mixing them produced
    a number that answered neither.

    So the caller is now deterministic: it reads its answers off the scenario. It is
    perfectly truthful and perfectly cooperative, which makes the result an explicit UPPER
    BOUND — the most that asking could possibly recover. That is a limitation to state, and
    it is vastly better than an instrument that hallucinates in an unknown direction.
    """

    def __init__(self, gt: dict, opening: str):
        self.gt = gt
        self.opening = opening.strip()
        self.violations: list[str] = []      # cannot leak: it never generates free text

    def respond(self, question: str) -> str:
        q = (question or "").lower()
        if "hurt" in q or "injured" in q:
            return self._victims()
        if "where" in q or "landmark" in q or "area" in q:
            return self._location()
        if "dangerous" in q or "hazard" in q:
            return self._hazards()
        return "I don't know."

    def _victims(self) -> str:
        raw = str(self.gt.get("victims") or "0").strip()
        n = int(re.sub(r"[^0-9]", "", raw) or 0)
        # A VICTIM IS NOT AN INJURED PERSON, and this line was asserting otherwise. On a
        # crime call the scenario says victims=1 AND services=[police]: the "victim" is the
        # person whose phone was snatched, and the scenario's own service list says no one
        # needs medical help. Translating that 1 into "One person is hurt" made the
        # instrument claim an injury its own ground truth denies — the agent then (rightly)
        # believed the caller, sent an ambulance, and was scored WRONG for it. Whether
        # anyone is hurt is encoded in the scenario as whether an ambulance is sent, so
        # that is what a faithful caller reads out.
        servs = {str(s).lower() for s in (self.gt.get("services") or [])}
        if n == 0 or not any("ambulance" in s for s in servs):
            return "Nobody is hurt."
        if n == 1:
            return "One person is hurt."
        return f"{n} people are hurt."

    def _location(self) -> str:
        loc = str(self.gt.get("location") or "").strip()
        return f"It is at {loc}." if loc else "I am not sure exactly."

    def _hazards(self) -> str:
        hz = [str(h) for h in (self.gt.get("hazards") or [])]
        return f"There is {', '.join(hz)}." if hz else "Nothing dangerous."


class CallerSim:
    """LLM caller. Superseded by FaithfulCaller — see that class for why. Kept for
    reference; it is what a distressed caller SOUNDS like, and what a bad instrument IS."""

    def __init__(self, llm, gt: dict, opening: str):
        self.llm = llm
        self.gt = gt
        self.opening = opening.strip()
        self.system = CALLER_SYSTEM.format(facts=_facts_block(gt, opening))
        self.history: list[dict] = []
        self.violations: list[str] = []

    def _ask_llm(self, question: str) -> str:
        if hasattr(self.llm, "_request"):
            return self.llm._request(question, self.system)
        return self.llm.chat(self.system, self.history, question).text

    def respond(self, question: str) -> str:
        """Answer the operator. Regenerate once if the reply leaks a label."""
        reply = (self._ask_llm(question) or "").strip()
        bad = leaks(reply)
        if bad:
            # One retry with the violation named. If it leaks again, strip the offending
            # words rather than feed the agent an answer key.
            self.violations.extend(bad)
            reply = (self._ask_llm(
                f"{question}\n\n(You just used the forbidden words {bad}. Say it again "
                f"describing only what you SEE, never naming a category.)") or "").strip()
            still = leaks(reply)
            if still:
                self.violations.extend(still)
                reply = _BANNED_RE.sub("", reply).strip() or "I... I don't know."
        self.history.append({"role": "user", "content": question})
        self.history.append({"role": "assistant", "content": reply})
        return reply
