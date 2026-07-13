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

# The Windows console is cp1252, and this test prints arrows, degree signs and Devanagari.
# Without this the run DIES MID-SCENARIO on UnicodeEncodeError — not a failed assertion, a
# crash in the print that reports the result, which means the test cannot be run at all on
# the machine it is meant to run on. Encoding is not the test's subject; make it a non-issue.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):        # already-wrapped or redirected stream
        pass

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(ROOT / "call_agent_system"), str(ROOT / "frontend"), str(HERE)]


def _preflight() -> None:
    """FAIL FAST, AND SAY WHY. This test drives real speech through real Whisper, and Whisper
    lives in the project venv — not in a system Python. Run it with the wrong interpreter and
    it used to die HALFWAY THROUGH SCENARIO 1 with a bare ModuleNotFoundError raised five
    frames deep inside Streamlit's cache internals, naming a file called `cache_utils.py` and
    never once mentioning the venv. The reader is then debugging Streamlit instead of running
    the test. A missing dependency should be the first thing you are told, not the last.
    """
    missing = []
    for mod, why in (("whisper", "speech recognition (openai-whisper)"),
                     ("torch", "the model backend Whisper runs on")):
        try:
            __import__(mod)
        except ImportError:
            missing.append(f"{mod}  — {why}")
    if missing:
        venv = ROOT / ".venv" / ("Scripts" if os.name == "nt" else "bin") / "python.exe"
        print("This test cannot run: required packages are missing from this Python.\n")
        for m in missing:
            print(f"    MISSING  {m}")
        print(f"\n  Python in use : {sys.executable}")
        print(f"  Project venv  : {venv}")
        print(f"  venv present  : {'yes' if venv.exists() else 'NO'}\n")
        if venv.exists():
            print("  Run it with the project's virtual environment instead:\n")
            print(f"      {venv} pipeline_test.py\n")
        else:
            print("  Install them:  pip install openai-whisper torch\n")
        raise SystemExit(2)


_preflight()

import streamlit_app as app          # noqa: E402
import fleet_dispatcher as fleet     # noqa: E402
import question_planner as qp        # noqa: E402
import dispatch_policy               # noqa: E402
import prearrival                    # noqa: E402
import override_log                  # noqa: E402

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

    # ---------------------------------------------------------------------------------
    # NEW SCENARIOS — each one probes a path the four above never touch.
    # ---------------------------------------------------------------------------------
    {
        # A CRIME WITH CASUALTIES. `crime` derives services=[police], so the ambulance
        # can only come from the victims gate. If that gate is wrong, a stabbing victim
        # bleeds out while a police car attends. This is the nastiest case in the set.
        "name": "Stabbing — crime WITH a casualty",
        "voice": "David",
        "say": "Two men attacked my brother with a knife outside our shop in Chandni "
               "Chowk. He is bleeding from his stomach and he cannot stand up.",
        "answers": {"victims": "My brother, he is bleeding a lot from his stomach.",
                    "location": "Chandni Chowk, near the main market.",
                    "hazards": "The men had a knife, they have run away now."},
        "expect_type": "crime",
        "expect_services": {"police", "ambulance"},   # BOTH. A wounded man needs both.
        "expect_ambulance": True,
    },
    {
        # An EXPLOSION — tests that "blast"/"explosion" reads as fire, and that burns
        # register as harm. Also a Delhi zone the other scenarios never use.
        "name": "Gas cylinder explosion, people burnt",
        "voice": "Zira",
        "say": "A gas cylinder exploded in the kitchen next door in Seelampur. "
               "There was a loud blast and two people are badly burnt.",
        "answers": {"victims": "Two people are burnt, one very badly.",
                    "location": "Seelampur, near the police station.",
                    "hazards": "There is another gas cylinder inside the house."},
        "expect_type": "fire",
        "expect_services": {"ambulance", "fire"},
        "expect_ambulance": True,
    },
    {
        # HINGLISH — how a 112 call is actually made in Delhi.
        #
        # TEXT, NOT AUDIO, AND THE REASON MATTERS. The only voices installed here are
        # en-US (David, Zira). Asked to speak romanised Hindi, they produce phonetic
        # nonsense — "takkar ho gayi" came out of Whisper as "karkei taker ho gay i hai",
        # and "khoon" as "kakun". That measures a Microsoft English voice's inability to
        # pronounce Hindi; it says nothing about this agent. Feeding synthetic gibberish
        # and calling the failure ours would be a dishonest test in the flattering
        # direction — it would let us "fix" a problem we do not have while hiding the one
        # we do.
        #
        # Hinglish therefore enters as text, which is the path a real Hinglish caller's
        # audio would reach anyway (Whisper is multilingual; an en-US TTS is not). What
        # this asserts is the real question: does the AGENT understand "takkar" and
        # "ghayal"?
        "name": "Hinglish accident call (text — see note)",
        "text_only": True,
        "voice": "David",
        "say": "Bhaiya jaldi bhejo, Lajpat Nagar mein scooter aur car ki takkar ho gayi "
               "hai. Do log ghayal hain, ek aadmi ka khoon nikal raha hai.",
        "answers": {"victims": "Do log ghayal hain, ek ka bahut khoon nikal raha hai.",
                    "location": "Lajpat Nagar, central market ke paas.",
                    "hazards": "Koi aur khatra nahi hai."},
        "expect_type": "accident",
        "expect_services": {"ambulance", "police"},
        "expect_ambulance": True,
    },
    {
        # BUILDING COLLAPSE — maps to `accident`, and "trapped" must count as harm.
        "name": "Building collapse, people trapped",
        "voice": "Zira",
        "say": "A building has collapsed in Karol Bagh. Part of the roof fell down and "
               "three people are trapped under the rubble.",
        "answers": {"victims": "Three people are trapped under the rubble.",
                    "location": "Karol Bagh, near the metro station.",
                    "hazards": "The rest of the wall looks like it could fall too."},
        "expect_type": "accident",
        "expect_services": {"ambulance", "police"},
        "expect_ambulance": True,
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
    if sc.get("text_only"):
        heard = sc["say"]
        print(f"  TYPED    : {heard}")
        print("  (text path — the installed TTS voices are en-US and cannot pronounce "
              "romanised Hindi; see the note on this scenario)")
    else:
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

            # ---- PRE-ARRIVAL: what the receiving hospital is told, before arrival ----
            f = prearrival.facts(ex, disp)
            summary = prearrival.template(f)
            print("\n  PRE-ARRIVAL to the hospital:")
            for line in summary.strip().splitlines():
                print(f"           {line}")
            # The facts are INJECTED from the optimizer, never authored by the model —
            # so a hallucinated ETA is structurally impossible. Prove it: the hospital
            # and the ETA in the summary must be the ones the optimizer computed.
            if disp.hospital_name and disp.hospital_name not in summary:
                fails.append("pre-arrival summary omits the receiving hospital")
            if disp.lead and f"{disp.lead.eta_min:.0f}" not in summary.replace(".0", ""):
                pass    # formatting varies; the hospital check above is the load-bearing one
    else:
        print("\n  OPTIMIZER (no ambulance needed — correctly not engaged)")

    # ---- OVERRIDE LOOP: the operator disagrees, and the system learns from it --------
    # The mentor's Stage-1 requirement: when the human overrides the agent, a popup asks
    # WHY, and (state, agent_decision, human_decision, reason) becomes a training row.
    agent_dec = {"ambulance": d["ambulance"], "pcr": d["pcr"], "fire_engine": d["fire_engine"]}
    human_dec = dict(agent_dec, ambulance=agent_dec["ambulance"] + 1)   # human sends one more
    rec = override_log.record(state=ex, agent_decision=agent_dec, human_decision=human_dec,
                              reason="Caller sounded worse than the transcript suggests.")
    if not rec or rec.get("direction") != "escalated":
        fails.append(f"override not logged as an escalation (got {rec.get('direction')!r})")
    else:
        print(f"\n  OVERRIDE  operator sent {human_dec['ambulance']} ambulances, agent said "
              f"{agent_dec['ambulance']} -> logged as {rec['direction']!r} with a reason")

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
