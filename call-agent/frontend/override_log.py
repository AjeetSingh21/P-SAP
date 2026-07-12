"""
Records every time the human operator overrules the agent, and why.

This is the mechanism that graduates the system from Stage 1 (partial automation,
recommendation-only) to Stage 2 (full automation). The agent proposes; the operator
disposes; and when the operator disagrees, the disagreement is captured as a training
example rather than being lost:

    (state, agent_decision, human_decision, reason)

Two things make this worth doing properly rather than as a demo prop.

**Under-triage is not symmetric with over-triage.** Sending too few units can kill
someone; sending too many wastes money. So an override is tagged with its direction
(the operator sent MORE than the agent, LESS, or something DIFFERENT), because a
learner trained on these must be penalised far more for the "less" cases. A plain
accuracy metric over this log would be actively dangerous.

**Overrides are rare, so they cold-start badly.** A live control room might produce a
handful a day. The fix is not to wait: the historical dispatch log is *already* a
record of human decisions — thousands of free expert demonstrations. Pre-train on
those (behavioural cloning), then use this log as the online fine-tuning signal.
agreement_stats() below is what tells you when agreement is high enough to graduate.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

LOG_DIR = Path(__file__).resolve().parent / "overrides"
LOG_PATH = LOG_DIR / "overrides.jsonl"

# Why the operator disagreed. These are the categories a reviewer can actually act on
# — "the agent was wrong" is useless; "the agent misheard the location" is a bug report.
REASONS = [
    "Agent misread the incident type",
    "Agent misjudged severity",
    "Agent got the location wrong",
    "Too few units for what the caller described",
    "Too many units — not warranted",
    "Chose the wrong vehicle or base",
    "Chose the wrong hospital",
    "Local knowledge the agent cannot have (traffic, event, access)",
    "Caller gave more information after the recommendation",
]


def _direction(agent: dict, human: dict) -> str:
    """Which way did the human move? The asymmetry that matters for safety."""
    a = sum(int(agent.get(k) or 0) for k in ("ambulance", "pcr", "fire_engine"))
    h = sum(int(human.get(k) or 0) for k in ("ambulance", "pcr", "fire_engine"))
    if h > a:
        return "escalated"      # human sent MORE — agent under-triaged (the dangerous one)
    if h < a:
        return "de-escalated"   # human sent LESS — agent over-triaged (costly, not deadly)
    return "redirected"         # same count, different unit/hospital/zone


def record(state: dict, agent_decision: dict, human_decision: dict,
           reason: str, note: str = "") -> dict:
    """Append one override. Returns the row written."""
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    row = {
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "operator": os.environ.get("PSAP_OPERATOR", "unknown"),
        "state": state,                    # the incident as the agent understood it
        "agent_decision": agent_decision,  # what the agent recommended
        "human_decision": human_decision,  # what the human actually did
        "direction": _direction(agent_decision, human_decision),
        "reason": reason,
        "note": note,
    }
    with LOG_PATH.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


def record_agreement(state: dict, agent_decision: dict) -> dict:
    """Log an ACCEPTED recommendation.

    Agreements must be logged too. A file containing only disagreements cannot tell you
    the agreement *rate*, and the agreement rate is the whole graduation criterion.
    """
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    row = {
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "operator": os.environ.get("PSAP_OPERATOR", "unknown"),
        "state": state,
        "agent_decision": agent_decision,
        "human_decision": agent_decision,
        "direction": "accepted",
        "reason": "",
        "note": "",
    }
    with LOG_PATH.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


def load() -> list[dict]:
    if not LOG_PATH.exists():
        return []
    rows = []
    with LOG_PATH.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return rows


def agreement_stats() -> dict:
    """The Stage-1 -> Stage-2 graduation dashboard.

    `under_triage_rate` is deliberately separated out: a system with 95% agreement whose
    every disagreement is an under-triage is NOT ready to run unsupervised.
    """
    rows = load()
    n = len(rows)
    if n == 0:
        return {"n": 0, "agreement_rate": None, "escalated": 0,
                "de_escalated": 0, "redirected": 0, "under_triage_rate": None,
                "top_reasons": []}

    accepted = sum(r["direction"] == "accepted" for r in rows)
    esc = sum(r["direction"] == "escalated" for r in rows)
    de = sum(r["direction"] == "de-escalated" for r in rows)
    red = sum(r["direction"] == "redirected" for r in rows)

    counts: dict[str, int] = {}
    for r in rows:
        if r.get("reason"):
            counts[r["reason"]] = counts.get(r["reason"], 0) + 1

    return {
        "n": n,
        "agreement_rate": accepted / n,
        "escalated": esc,
        "de_escalated": de,
        "redirected": red,
        "under_triage_rate": esc / n,   # the agent sent too little; the human caught it
        "top_reasons": sorted(counts.items(), key=lambda kv: kv[1], reverse=True)[:5],
    }
