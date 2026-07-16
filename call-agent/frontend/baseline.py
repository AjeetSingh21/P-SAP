"""
The human baseline the Call Agent is actually competing against.

This is not a figure from a paper or a plausible guess. It is measured, from the Delhi
Police dispatch log: the gap between *call received at PA-100* and *unit dispatched to
a vehicle*, over 109,945 real calls in January 2019.

    median 3.97 min · mean 6.20 min · p90 10.02 min

That gap is the whole reason the Call Agent exists, and until now the project could not
say how big it was. It is also, crucially, **not queueing**: call volume swings 10.8x
between 04:00 and 22:00 while the delay stays flat (r = +0.025), and fleet utilisation
is only 11%. Nobody is waiting for a vehicle. They are waiting for a human to finish
processing the call.

So the agent's opponent is not an ambulance that is too far away. It is four minutes of
listening, understanding, deciding, and typing — which is exactly the work an extraction
model does in seconds.

THE HONEST PART, which must travel with every number this module produces: being fast is
the easy half. Our agent extracts in seconds but scores 0.76 field accuracy and 0.133
end-to-end task success. A wrong dispatch delivered in two seconds is worse than a
correct one in four minutes. The time saved below is therefore an OPPORTUNITY, not an
achievement — and the remaining work is accuracy, not latency.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
CALIBRATION = REPO_ROOT / "training-kit" / "build" / "calibration.json"

# Fallbacks, used only if calibration.json is absent. These are the measured values.
_FALLBACK = {
    "median_min": 3.97, "mean_min": 6.20, "p90_min": 10.02,
    "n_rows": 109945, "corr_volume_vs_delay": 0.025,
}
CALLS_PER_MONTH = 137_791

# What the Call Agent scores today. Latency is not the bottleneck; accuracy is.
# Updated 2026-07-16 from the latest measured runs:
#   field accuracy  — mtp2_eval/e2e_v2_report.json (lenient, local Gemma-3, n=30)
#   task success    — same report, 0.433 scripted; the responsive-dialogue arm
#                     (dialogue_responsive_report.json) reaches 0.567.
AGENT_FIELD_ACCURACY = 0.814     # mtp2_eval/e2e_v2_report.json — lenient, n=30
AGENT_E2E_TASK_SUCCESS = 0.433   # mtp2_eval/e2e_v2_report.json — n=30 (0.567 with dialogue)


@lru_cache(maxsize=1)
def human() -> dict:
    """The measured human call-handling delay."""
    if CALIBRATION.exists():
        try:
            q = json.loads(CALIBRATION.read_text(encoding="utf-8"))["queueing"]
            return {k: q.get(k, _FALLBACK[k]) for k in _FALLBACK}
        except (KeyError, json.JSONDecodeError):
            pass
    return dict(_FALLBACK)


def is_measured() -> bool:
    return CALIBRATION.exists()


def compare(agent_seconds: float) -> dict:
    """Agent latency against the human baseline, plus what it would mean at scale."""
    h = human()
    human_s = h["median_min"] * 60.0
    saved_s = human_s - agent_seconds
    return {
        "human_seconds": human_s,
        "agent_seconds": agent_seconds,
        "saved_seconds": saved_s,
        "speedup": (human_s / agent_seconds) if agent_seconds > 0 else float("inf"),
        "saved_hours_per_month": max(0.0, saved_s) * CALLS_PER_MONTH / 3600.0,
        "calls_per_month": CALLS_PER_MONTH,
        "n_observations": h["n_rows"],
    }
