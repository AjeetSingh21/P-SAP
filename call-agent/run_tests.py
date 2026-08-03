"""Run the Call Agent test suite in one command.

    call-agent\\.venv\\Scripts\\python.exe call-agent\\run_tests.py          # the three gates
    call-agent\\.venv\\Scripts\\python.exe call-agent\\run_tests.py --full   # plus the accuracy run

Why this exists: the four tests each need the right interpreter, the right working
directory, and Ollama already serving — and they need to be read in the right order,
because a pass on the fast one means nothing if the safety scan is failing. That
sequence used to live only in RUNBOOK.md and in one person's head.

Three of the four are GATES: they exit non-zero and the suite fails.

    stress_test.py   28 hostile calls. Asserts a dispatch outcome for each, because a
                     crash is not the failure that matters here - a plausible-looking
                     WRONG ambulance is.
    cue_safety.py    5,000 ASR-degraded transcripts, scanned for a cue that can be
                     reached from a different word. This is the one that caught `look`
                     decaying into `loot` and rerouting a cardiac arrest to the police.
    pipeline_test.py 8 scenarios end to end, real speech through real Whisper.

The fourth, e2e_live.py, is a MEASUREMENT, not a gate. It scores 30 calls against ground
truth and reports; there is no threshold it can fail, and a 1B model moves a couple of
points between runs, so wiring it to a pass/fail line would only produce a flaky build.
It is also slow (~11 min), hence --full.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parent / "mtp2_eval"
OLLAMA_TAG = "gemma3:7b"

GATES = [
    ("junk_guard_test.py", "a collapsed Whisper decode is refused, and real speech is not"),
    ("hindi_call_test.py", "a Hindi caller is understood, and answered, in Hindi"),
    ("zone_match_test.py", "a location the geo-engine is unsure of is not reported as certain"),
    ("handoff_test.py", "Stage-2 hand-back to a human fires when it must, and not otherwise"),
    ("clarify_fold_test.py", "a caller's answer survives being folded into the incident"),
    ("stress_test.py", "28 hostile calls, each asserting a dispatch outcome"),
    ("cue_safety.py", "5,000 ASR-degraded transcripts scanned for cue collisions"),
    ("pipeline_test.py", "8 scenarios end to end, real speech through real Whisper"),
]
MEASUREMENT = ("e2e_live.py", "accuracy on 30 calls against ground truth")


def ollama_ready() -> tuple[bool, str]:
    """Ollama serving, with the tag the backend asks for."""
    try:
        with urllib.request.urlopen("http://localhost:11434/api/tags", timeout=3) as r:
            names = {m.get("name") for m in json.load(r).get("models", [])}
    except Exception:
        return False, (
            "Ollama is not answering on http://localhost:11434.\n"
            "  Start it in its own window:  ollama serve"
        )
    if OLLAMA_TAG not in names:
        return False, (
            f"Ollama is running but has no `{OLLAMA_TAG}`.\n"
            f"  Pull a Gemma 3 and alias it:  ollama pull gemma3:4b\n"
            f"                                ollama cp gemma3:4b {OLLAMA_TAG}"
        )
    return True, ""


def run(script: str, blurb: str) -> tuple[str, int, float]:
    print("=" * 78)
    print(f"  {script}  -  {blurb}")
    print("=" * 78, flush=True)
    # Force UTF-8 on the child: several tests print box-drawing and arrows, and the
    # default Windows console codepage raises UnicodeEncodeError on them.
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    t0 = time.perf_counter()
    code = subprocess.call([sys.executable, "-u", script], cwd=EVAL_DIR, env=env)
    return script, code, time.perf_counter() - t0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--full", action="store_true",
                    help="also run the 30-call accuracy measurement (~11 min)")
    args = ap.parse_args()

    if "venv" not in sys.executable and ".venv" not in sys.executable:
        print("Warning: this does not look like the project's Python. Whisper lives only in\n"
              "the virtualenv, so pipeline_test will fail. Use:\n"
              "  call-agent\\.venv\\Scripts\\python.exe call-agent\\run_tests.py\n", flush=True)

    ready, why = ollama_ready()
    if not ready:
        print("Cannot start - every test below reads a call with the local model.\n")
        print(why)
        return 2

    results = [run(s, b) for s, b in GATES]
    if args.full:
        results.append(run(*MEASUREMENT))

    print("=" * 78)
    print("  SUMMARY")
    print("=" * 78)
    failed = 0
    for script, code, secs in results:
        if script == MEASUREMENT[0]:
            verdict = "REPORTED"           # a measurement has no pass/fail line
        elif code == 0:
            verdict = "PASS"
        else:
            verdict = "FAIL"
            failed += 1
        print(f"  {verdict:<9}{script:<20}{secs:6.1f}s")

    if failed:
        print(f"\n  {failed} of {len(GATES)} gates FAILED. Scroll up - the failing test says why.")
        return 1
    print("\n  All gates pass.")
    if not args.full:
        print("  Accuracy not measured. Add --full to score 30 calls (~11 min).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
