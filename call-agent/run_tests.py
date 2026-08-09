"""Run the Call Agent test suite in one command.

    call-agent\\.venv\\Scripts\\python.exe call-agent\\run_tests.py          # all eighteen gates
    call-agent\\.venv\\Scripts\\python.exe call-agent\\run_tests.py --full   # plus the accuracy run

Why this exists: every test below needs the right interpreter, the right working
directory, and Ollama already serving — and they need to be read in the right order,
because a pass on the fast one means nothing if the safety scan is failing. That
sequence used to live only in RUNBOOK.md and in one person's head.

All eighteen are GATES: any one of them exits non-zero and the suite fails.

    junk_guard_test.py   a collapsed Whisper decode is refused, and real speech is not.
    hindi_call_test.py   a Hindi caller is understood, and answered, in Hindi.
    zone_match_test.py   a location the geo-engine is unsure of is not reported as
                         certain - the failure that sent an ambulance to the wrong
                         district with full confidence.
    handoff_test.py      Stage-2 hand-back to a human fires when it must, and not
                         otherwise.
    clarify_fold_test.py a caller's answer survives being folded into the incident.
                         This is the one that caught a spoken "two" being discarded
                         before anyone could read it.
    cue_reachability_test.py  every injury cue can fire, and every script the cues use has
                         word boundaries. Three times a cue has shipped here that could
                         never match - `\bनहीं\b` never matched anything, because the
                         anusvara is category Mn and not alphanumeric, so Hindi negation
                         had never worked.
    standdown_gate_test.py    an ambulance is withheld only where nobody is KNOWN to be
                         hurt. Measured before this gate existed: 110 of 158 no-injury
                         FIRs got one anyway, because incident TYPE short-circuited the
                         injury check.
    turnout_test.py      the ETA an operator sees includes the 2.18 min a real CATS
                         ambulance takes to leave, and adding it moved no ambulance.
                         The other gates cannot catch this - every pipeline scenario
                         clears 30 minutes with or without the mobilisation time.
    road_enable_test.py  road ETAs switch themselves on for a router you host, and stay
                         off otherwise. The case that matters is the fresh clone: it must
                         send nothing off-box for a user who never asked.
    road_parity_test.py  the console and Streamlit quote the same road numbers, because
                         they now share one implementation instead of mirroring it. Also
                         asserts neither file calls road_eta.minutes directly, so the
                         mirror cannot be reintroduced by a later edit.
    road_perunit_test.py each ambulance's road time is measured from the base THAT unit is
                         leaving. leg_coords resolved only the lead, so a dispatch drawing
                         from three stations showed one drive time against all three - a
                         plausible number in the wrong place, which is this project's
                         recurring failure shape.
    hazard_cue_test.py   a hazard the caller names is recorded whatever words they choose.
                         Caught on a spoken call: "a strong smell of gas" recorded NO
                         hazard, because the table held "gas smell" and only that word
                         order. An ambulance went to a gas leak and no engine did.
    gazetteer_test.py    a Delhi locality that is not a police station name still resolves,
                         and a weak derived match is never called certain. Measured on
                         1,500 held-out real addresses: the matcher was 33% accurate and
                         54% accurate on the answers it called confident.
    provenance_honesty_test.py  the reason the console gives for a unit count is TRUE. The
                         ambulance count said "the learned log has no data on this vehicle"
                         while a policy learned from 59,241 CATS incidents sat in the repo,
                         rejected on purpose. A decision was being shown as an absence.
    sarvam_asr_test.py   the opt-in remote ear is OFF unless switched on, and every
                         failure falls back to local Whisper. Whisper `small` is the
                         largest that fits beside Gemma and mishears Hindi badly enough
                         to break dispatch: "दो लोग घायल हैं" -> "तो लोग गायल है", and
                         one consonant is the whole number. Never contacts the network.
    stress_test.py       28 hostile calls. Asserts a dispatch outcome for each, because
                         a crash is not the failure that matters here - a plausible-
                         looking WRONG ambulance is.
    cue_safety.py        5,000 ASR-degraded transcripts, scanned for a cue that can be
                         reached from a different word. This is the one that caught
                         `look` decaying into `loot` and rerouting a cardiac arrest to
                         the police. Slow: ~6 min.
    pipeline_test.py     8 scenarios end to end, real speech through real Whisper.
                         Slowest: ~11 min, and the only gate that exercises audio.

They run cheapest-first on purpose. The first sixteen finish in about twenty seconds
between them, so a broken environment or an obvious regression surfaces immediately
rather than seventeen minutes in.

e2e_live.py is a MEASUREMENT, not a gate. It scores 30 calls against ground truth and
reports; there is no threshold it can fail, and a 1B model moves a couple of points
between runs, so wiring it to a pass/fail line would only produce a flaky build. It is
also slow (~11 min), hence --full.

EXIT CODES, AND WHY THEY ARE DIFFERENT
--------------------------------------
    0  every gate passed
    1  a gate FAILED - the system is wrong, scroll up and read which
    2  the suite never STARTED - Ollama is not serving, or lacks the tag

2 is deliberately not 1. This project has already recorded an environment failure as a
measurement once: a run started with too little memory got HTTP 500 on all 149 requests
and wrote 149 rows of `valid=0` as though they were results. A machine that cannot load
the model has measured nothing, and must not be able to report a failure that looks like
a finding.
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
    ("cue_reachability_test.py", "every injury cue can fire, and every script has boundaries"),
    ("standdown_gate_test.py", "an ambulance is withheld only where nobody is KNOWN to be hurt"),
    ("turnout_test.py", "the reported ETA includes real mobilisation, and no unit moved"),
    ("road_enable_test.py", "road ETAs switch on for your own router, and stay off otherwise"),
    ("road_parity_test.py", "the console and Streamlit quote the same road numbers"),
    ("road_perunit_test.py", "each ambulance's road time is measured from ITS OWN base"),
    ("hazard_cue_test.py", "a hazard the caller names is recorded, whatever words they use"),
    ("gazetteer_test.py", "Delhi localities resolve, and a weak match never claims certainty"),
    ("provenance_honesty_test.py", "the console's reason for a unit count is true"),
    ("sarvam_asr_test.py", "the remote ear is off by default and never costs a dispatch"),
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
