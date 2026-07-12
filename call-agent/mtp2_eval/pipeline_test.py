"""FULL PIPELINE TEST — voice in, ambulance out. Nothing mocked.

    python pipeline_test.py            # run every scenario
    python pipeline_test.py --only 3   # run one

WHAT IT DRIVES, in the same order a real 112 call does:

    spoken audio  ->  Whisper (local)          the caller's voice
                  ->  Agent 1  (extract_v2)    what happened, how bad, where, who is hurt
                  ->  Agent 2  (dispatch)      which services, how many vehicles
                  ->  Optimizer (fleet)        WHICH ambulance, from WHICH base, WHICH
                                               hospital, and does the 30-minute chain close
                  ->  Pre-arrival summary      what the hospital is told before arrival

Every stage is the REAL one the Streamlit app calls. The audio is real synthesised speech
through the real Whisper model, not a canned transcript — if Whisper mishears, this test
sees exactly what the operator would see.

EACH SCENARIO CARRIES ITS OWN EXPECTATIONS, so this is a test and not a demo: it asserts
the incident type, the services, and whether an ambulance should roll. A pipeline that
runs end to end while dispatching a fire engine to a heart attack is not "working".
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(ROOT / "call_agent_system"), str(ROOT / "frontend"), str(HERE)]

import streamlit_app as app          # noqa: E402
import fleet_dispatcher as fleet     # noqa: E402
import question_planner as qp        # noqa: E402
import dispatch_policy               # noqa: E402

ENGINE = "gemma3_7b"

# Two installed Windows voices — a different speaker per call, so this is not one voice
# memorised. `answers` are what the caller says when the agent asks a clarifying question.
SCENARIOS = [
    {
        "name": "Highway crash, multiple casualties",
        "voice": "David",
        "say": "There has been a bad car crash on Ring Road near Karol Bagh. "
               "Two people are injured and one man is bleeding badly and not moving.",
        "answers": {"victims": "Two people are hurt, one is bleeding heavily.",
                    "location": "Ring Road near Karol Bagh metro station.",
                    "hazards": "Petrol is leaking from one of the cars."},
        "expect_type": "accident",
        # A FIRE ENGINE IS CORRECT HERE, and this expectation says so deliberately. The
        # caller reports petrol leaking from the tank; a real control room puts an engine
        # on standby, because the hazard is ignition and it is cheaper to stand one down
        # than to summon it late. Note the engine appears only AFTER the clarifying
        # question is answered — which is the clearest evidence the dialogue is doing
        # real work and not decoration. The incident is still an `accident`: a leaking
        # tank is an accident WITH a fire hazard, not a fire.
        "expect_services": {"ambulance", "police", "fire"},
        "expect_ambulance": True,
    },
    {
        "name": "House fire, child trapped",
        "voice": "Zira",
        "say": "The house next door has caught fire. There is smoke everywhere "
               "and a child is still trapped inside. We are in Rohini sector four.",
        "answers": {"victims": "One child is still inside the house.",
                    "location": "Rohini sector four.",
                    "hazards": "The fire is spreading to the next house."},
        "expect_type": "fire",
        "expect_services": {"ambulance", "fire"},
        "expect_ambulance": True,
    },
    {
        "name": "Cardiac arrest at home",
        "voice": "Zira",
        "say": "My father has collapsed and he is not breathing. "
               "Please send an ambulance to Lajpat Nagar quickly.",
        "answers": {"victims": "Just my father, he is not breathing.",
                    "location": "Lajpat Nagar, near the main market.",
                    "hazards": "Nothing dangerous here."},
        "expect_type": "medical",
        "expect_services": {"ambulance"},
        "expect_ambulance": True,
    },
    {
        "name": "Phone snatching, nobody hurt",
        "voice": "David",
        "say": "Someone on a motorcycle snatched my phone near Connaught Place "
               "and rode away. I am not hurt, I just need the police.",
        "answers": {"victims": "Nobody is hurt.",
                    "location": "Connaught Place, outer circle.",
                    "hazards": "Nothing dangerous."},
        "expect_type": "crime",
        "expect_services": {"police"},
        "expect_ambulance": False,          # the whole point: no ambulance to a phone theft
    },
]


def say_to_wav(text: str, voice_hint: str) -> bytes:
    """Real speech, via Windows SAPI. Returns WAV bytes exactly as st.audio_input would."""
    out = Path(tempfile.gettempdir()) / f"psap_{abs(hash(text)) % 10**8}.wav"
    ps = (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        f"try {{ $s.SelectVoice('Microsoft {voice_hint} Desktop') }} catch {{}}; "
        f"$s.SetOutputToWaveFile('{out}'); "
        f"$s.Speak('{text.replace(chr(39), chr(39) * 2)}'); $s.Dispose()"
    )
    subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                   capture_output=True, timeout=180)
    if not out.exists():
        raise RuntimeError(f"TTS produced no file for {voice_hint}")
    return out.read_bytes()


def run(sc: dict) -> dict:
    fails: list[str] = []
    print("=" * 78)
    print(f"SCENARIO: {sc['name']}   (voice: Microsoft {sc['voice']})")
    print("=" * 78)

    # ---- the caller speaks -------------------------------------------------
    wav = say_to_wav(sc["say"], sc["voice"])
    heard = app.transcribe_audio(wav)
    print(f"  SPOKEN   : {sc['say']}")
    print(f"  WHISPER  : {heard!r}")
    if app.is_junk_transcript(heard) or len(heard.split()) < 4:
        fails.append("Whisper produced nothing usable")
        return {"name": sc["name"], "fails": fails}

    # ---- AGENT 1: understand ----------------------------------------------
    ex = app.extract_from_text(heard, ENGINE)
    print(f"\n  AGENT 1  type={ex.get('type')}  severity={ex.get('severity')}  "
          f"victims={ex.get('victims')}  location={ex.get('location')!r}")
    print(f"           services={ex.get('services')}  hazards={ex.get('hazards')}")

    # ---- the agent asks for what is missing -------------------------------
    evidence, asked, qa = heard, set(), []
    for _ in range(3):
        slot = qp.next_slot(ex, evidence, asked)
        if slot is None:
            break
        ans = sc["answers"].get(slot, "I don't know.")
        print(f"           ASKS  -> {qp.question_for(slot)}")
        print(f"           CALLER-> {ans}")
        asked.add(slot)
        qa.append((slot, ans))
        evidence = qp.transcript_for_extraction(heard, qa)
        ex = qp.apply_answers(app.extract_from_text(evidence, ENGINE), qa)
    print(f"\n  AGENT 1' type={ex.get('type')}  severity={ex.get('severity')}  "
          f"victims={ex.get('victims')}  location={ex.get('location')!r}")

    if ex.get("type") != sc["expect_type"]:
        fails.append(f"type={ex.get('type')!r}, expected {sc['expect_type']!r}")

    # ---- AGENT 2: what and how many ---------------------------------------
    d = app.rule_based_dispatch(ex)
    got_serv = {k for k, v in (("ambulance", d["ambulance"]), ("police", d["pcr"]),
                               ("fire", d["fire_engine"])) if v > 0}
    print(f"\n  AGENT 2  ambulance={d['ambulance']}  police={d['pcr']}  "
          f"fire={d['fire_engine']}")
    lead_field = "pcr" if d["pcr"] else ("ambulance" if d["ambulance"] else "fire_engine")
    print(f"           {lead_field} count: {d['_why'][lead_field]}")
    if got_serv != sc["expect_services"]:
        fails.append(f"services={sorted(got_serv)}, expected {sorted(sc['expect_services'])}")
    if bool(d["ambulance"]) != sc["expect_ambulance"]:
        fails.append(f"ambulance={d['ambulance']}, expected "
                     f"{'>0' if sc['expect_ambulance'] else '0'}")

    # ---- OPTIMIZER: which vehicle, which hospital, does 30 min close? ------
    if not fleet.available():
        fails.append("optimizer build data missing")
        return {"name": sc["name"], "fails": fails}

    if d["ambulance"] > 0:
        disp = fleet.get_dispatcher().dispatch_for(ex.get("location") or "",
                                                   d["ambulance"])
        if disp is None:
            fails.append("optimizer could not match the location to any zone")
        else:
            print(f"\n  OPTIMIZER zone={disp.zone.name} (match {disp.zone.score:.2f})"
                  f"{'' if disp.zone.confident else '  [NEEDS OPERATOR CONFIRMATION]'}")
            # A vehicle routed to a zone we are not confident about is an ambulance sent
            # to the wrong address. "The 30-min chain closed" is meaningless if it closed
            # to the wrong part of the city, so this is a FAILURE, not a warning.
            if not disp.zone.confident:
                fails.append(f"zone {disp.zone.name!r} matched at only "
                             f"{disp.zone.score:.2f} — would dispatch to the wrong place")
            for a in disp.assignments:
                print(f"           unit {a.unit} from {a.base_name} "
                      f"— ETA {a.eta_min:.1f} min"
                      f"{'' if a.within_budget else '  [OVER BUDGET]'}")
            print(f"           hospital: {disp.hospital_name} "
                  f"({disp.hospital_min:.1f} min from scene)")
            for leg, mins in disp.chain():
                print(f"             {leg:<18} {mins:5.1f} min")
            print(f"           TOTAL {disp.total_min:.1f} min "
                  f"(budget {fleet.TOTAL_BUDGET_MIN:.0f})  -> "
                  f"{'MEETS the 30-min standard' if disp.meets_standard else 'MISSES'}")
            if not disp.assignments:
                fails.append("no ambulance could be assigned")
            elif not disp.meets_standard:
                fails.append(f"30-min chain does NOT close ({disp.total_min:.1f} min)")
    else:
        print("\n  OPTIMIZER (no ambulance needed — correctly not engaged)")

    print(f"\n  RESULT: {'PASS' if not fails else 'FAIL -> ' + '; '.join(fails)}\n")
    return {"name": sc["name"], "fails": fails}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", type=int, default=None)
    args = ap.parse_args()

    scs = SCENARIOS if args.only is None else [SCENARIOS[args.only - 1]]
    print(f"\nWhisper available : {app.whisper_available()}")
    print(f"Optimizer data    : {fleet.available()}")
    print(f"Learned policy    : {dispatch_policy.is_learned()}\n")

    results = [run(sc) for sc in scs]
    print("=" * 78)
    print("SUMMARY")
    print("=" * 78)
    bad = 0
    for r in results:
        ok = not r["fails"]
        bad += not ok
        print(f"  {'PASS' if ok else 'FAIL'}  {r['name']}")
        for f in r["fails"]:
            print(f"          - {f}")
    print(f"\n  {len(results) - bad}/{len(results)} scenarios pass")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
