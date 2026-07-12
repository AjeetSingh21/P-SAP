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
    if victims and victims not in {"0", "none", ""}:
        lines.append(f"- People hurt: {victims}. Describe them as injured people, "
                     f"not as a statistic.")
    else:
        lines.append("- People hurt: nobody is hurt, as far as you can see.")
    lines.append(f"- What you can see around you: "
                 f"{', '.join(hazards) if hazards else 'nothing else unusual'}")
    return "\n".join(lines)


class CallerSim:
    """A caller who answers questions from a private scenario."""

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
