"""
Sarvam AI as the Call Agent's brain — a frontend adapter. The backend is untouched.

WHY SARVAM AND NOT A FINE-TUNE
------------------------------
Agent 1's job is to understand a 112 call. In India that call is rarely clean English:
it is Hinglish, code-switched mid-sentence, under stress. Sarvam's models are trained
for exactly that.

Fine-tuning our own Hinglish model is not the alternative. It would need thousands of
labelled Hinglish calls, a GPU, and weeks — and the labels do not exist. Sarvam has
already done that work. We call it.

WHAT LEAVES THE MACHINE, AND WHAT DOES NOT
------------------------------------------
This sends ONE call's text to Sarvam's API and gets a structured incident back. That is
all. It never uploads a dataset, and no file is read here. Point it at demo or synthetic
calls; keep confidential records off it.

If a real deployment must keep caller data on-premises (India's DPDP Act makes this a
live question for medical and crime data), the local Gemma path already in this app is
the fallback, and `training-kit/hinglish_test.py` measures what that fallback costs.
That is a design decision to make with evidence, not a limitation to apologise for.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

from extract_v2 import EXTRACTION_PROMPT_V2, parse_json, post_process

REPO_ROOT = Path(__file__).resolve().parents[2]

# Overridable without editing code — Sarvam's API surface moves faster than this file.
# `sarvam-m` was retired; as of 2026-07 the API offers `sarvam-30b` and `sarvam-105b`.
#
# WHY 105b AND NOT THE CHEAPER 30b: both are REASONING models — they think into
# `reasoning_content` before writing the answer into `content`. On this task sarvam-30b's
# reasoning trace runs 10,000-13,000 tokens, which is more than the max_tokens ceiling
# this API tier allows (8000 is rejected outright), so it ALWAYS stops at
# finish_reason='length' with content=None. It is not slow or expensive — it is
# structurally unable to finish. `reasoning_effort: "low"` does not shorten it.
#
# sarvam-105b reasons in ~5,700 tokens and finishes cleanly within 4000 output tokens.
# Counter-intuitively the bigger model is the usable one.
CHAT_URL = os.environ.get("SARVAM_CHAT_URL", "https://api.sarvam.ai/v1/chat/completions")
MODEL = os.environ.get("SARVAM_MODEL", "sarvam-105b")
MAX_TOKENS = int(os.environ.get("SARVAM_MAX_TOKENS", "4000"))


def _load_env() -> None:
    for p in (REPO_ROOT / ".env", REPO_ROOT / "call-agent" / ".env"):
        if p.exists():
            for line in p.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def api_key() -> str | None:
    _load_env()
    return os.environ.get("SARVAM_API_KEY")


def check_requirements() -> tuple[bool, str]:
    """Same contract as the app's other adapters, so the UI can gate on it."""
    if not api_key():
        return False, (
            "No SARVAM_API_KEY found. Get a key at https://dashboard.sarvam.ai, then "
            "create a file `.env` in the repo root containing:\n"
            "    SARVAM_API_KEY=your_key_here\n"
            "`.env` is gitignored, so the key will not be committed."
        )
    return True, "ready"


def available() -> bool:
    return check_requirements()[0]


def _post(payload: dict, key: str) -> dict:
    req = urllib.request.Request(
        CHAT_URL,
        data=json.dumps(payload).encode(),
        headers={
            "Content-Type": "application/json",
            # Sarvam has used both header styles across API versions; send both so a
            # key rotation on their side does not silently 401 us.
            "Authorization": f"Bearer {key}",
            "api-subscription-key": key,
        },
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode())






def extract(transcript: str) -> dict:
    """Hinglish call text in → structured incident out.

    Uses the SAME prompt and the SAME deterministic post-processing as the local model,
    so a Sarvam-vs-Gemma comparison measures the model and nothing else. Services and
    hazards are still derived from `type` here rather than asked for — that is dispatch
    policy, and no model should be re-deriving a lookup table on a live emergency call.
    """
    ok, msg = check_requirements()
    if not ok:
        raise RuntimeError(msg)

    t0 = time.perf_counter()
    try:
        data = _post({
            "model": MODEL,
            "messages": [{"role": "user",
                          "content": EXTRACTION_PROMPT_V2.format(conversation=transcript)}],
            "temperature": 0.0,
            # Room for the reasoning trace AND the answer — see the MODEL note above.
            "max_tokens": MAX_TOKENS,
        }, api_key())
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")[:200]
        if e.code == 401:
            raise RuntimeError("Sarvam rejected the API key (401). Check SARVAM_API_KEY.") from e
        if e.code == 429:
            raise RuntimeError("Sarvam rate limit hit (429). Wait and retry.") from e
        raise RuntimeError(f"Sarvam API error {e.code}: {body}") from e
    except urllib.error.URLError as e:
        raise RuntimeError(f"Could not reach Sarvam ({e.reason}). Check your connection.") from e

    try:
        msg = data["choices"][0]["message"]
    except (KeyError, IndexError) as e:
        raise RuntimeError(f"Unexpected Sarvam response shape: {str(data)[:200]}") from e

    text = msg.get("content")
    if not text:
        # Reasoning models sometimes stop after thinking and never write the answer.
        # The JSON is occasionally still recoverable from the reasoning trace.
        text = msg.get("reasoning_content") or ""

    parsed = parse_json(text)
    if not parsed:
        # REFUSE to return an incident here. post_process() fills unknown fields with
        # defaults (type -> "medical", severity -> "medium"), so an empty reply would
        # sail through as a confident, plausible, ENTIRELY INVENTED medical emergency.
        # A dispatch system must fail loudly, never plausibly.
        finish = (data.get("choices") or [{}])[0].get("finish_reason")
        raise RuntimeError(
            f"Sarvam returned no usable JSON (finish_reason={finish!r}). The model may "
            f"have spent its whole token budget reasoning. Raise max_tokens, or set "
            f"SARVAM_MODEL to a non-reasoning model in .env."
        )

    out = post_process(parsed, transcript)
    out["_latency"] = time.perf_counter() - t0
    out["_backend"] = f"sarvam:{MODEL}"
    # Kept so a clarifying answer can be folded in locally rather than costing another
    # 15-second round-trip. This model reasons for ~5,500 characters before it answers.
    out["_raw"] = parsed
    return out


if __name__ == "__main__":
    import sys
    ok, msg = check_requirements()
    print(msg)
    if not ok:
        raise SystemExit(1)
    call = (sys.argv[1] if len(sys.argv) > 1 else
            "Bhaiya jaldi aao, yahan Connaught Place pe accident ho gaya hai, "
            "ek aadmi ko bahut chot lagi hai, khoon nikal raha hai!")
    print(f"\ncall: {call}\n")
    r = extract(call)
    for k, v in r.items():
        print(f"  {k:<12} {v}")
