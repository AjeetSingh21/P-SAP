"""Spoken Delhi calls the system has never been tuned on. Does it hold up, or only pass?

WHY THIS EXISTS, AND WHY IT IS NOT pipeline_test
------------------------------------------------
`pipeline_test.py` drives eight spoken scenarios end to end and they all pass. They have
also been in the repository long enough to have been read while fixing things, and a
scenario you have looked at while debugging is no longer an independent measurement of
whether the system generalises. Every one of the eight names a place the geo-engine was
demonstrably able to match.

So these are DIFFERENT calls, in different parts of Delhi, chosen against the system rather
than for it. Three of them target failures found on 9 August 2026 and are expected to be the
hard ones:

  * DROWNING and TRAPPED are not in `_INJURY_CUES`. After 23fccfb `_injured` returns None
    for them rather than a confident False, and None must dispatch. If either of these
    comes back with no ambulance, the stand-down fix is wrong and it is wrong in the
    direction that kills people.
  * A caller who says nobody is hurt must still get the right SERVICES. Withholding an
    ambulance is correct there; withholding the police is not.
  * Locations are real Delhi localities that appear nowhere in the existing scenarios, so
    zone matching is measured on names it has not already been proven against.

WHAT THIS CANNOT TELL YOU
-------------------------
The voice is Windows SAPI, not a person. It does not stammer, talk over the operator, cry,
or ring from a moving vehicle with a horn going. It is clean en-US speech, so this measures
the pipeline under FAVOURABLE audio and a real 112 line would be worse. The installed voices
also cannot pronounce romanised Hindi — `pipeline_test` documents the same limit and routes
its Hinglish scenario through text for exactly that reason.

Ground truth here is my own judgement of what a Delhi control room should send, not a
labelled dataset. Read the printed transcript, not just the verdict.

    call-agent\\.venv\\Scripts\\python.exe call-agent\\mtp2_eval\\delhi_field_test.py
"""
from __future__ import annotations

import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(ROOT / "call_agent_system"), str(ROOT / "frontend"), str(HERE)]

import pipeline_test as pt  # noqa: E402  reuse its TTS, preflight and engine choice
import question_planner as qp  # noqa: E402
import streamlit_app as app  # noqa: E402

ENGINE = pt.ENGINE

# `must_dispatch_ambulance` is the safety assertion. `expect_type` is left out where more
# than one type is defensible — penalising a model for a taxonomy that has no "public
# disorder" is how you get a number that means nothing.
CALLS = [
    {
        "name": "Scooter under a bus, Nehru Place",
        "voice": "David",
        "say": "A scooter has gone under a bus near Nehru Place. The rider is on the road "
               "and his leg is bleeding. Please send help fast.",
        "answers": {"victims": "One man, the scooter rider.",
                    "location": "Outside Nehru Place metro station.",
                    "hazards": "Traffic is still moving around him."},
        "must_dispatch_ambulance": True,
        "expect_type": "accident",
        "why": "Plain injury language. If this fails, something basic is broken.",
    },
    {
        "name": "Drowning in the Yamuna, ITO bridge",
        "voice": "Zira",
        "say": "Someone has fallen into the Yamuna near I T O bridge and he is drowning. "
               "He is going under the water. Nobody can reach him.",
        "answers": {"victims": "One man in the water.",
                    "location": "Yamuna river near I T O bridge.",
                    "hazards": "The current is very strong."},
        "must_dispatch_ambulance": True,
        "why": "DROWNING is not in _INJURY_CUES. Before 23fccfb this read as a confident "
               "'nobody is hurt'. It must now be None, and None must send.",
    },
    {
        "name": "Building collapse, Chandni Chowk",
        "voice": "David",
        "say": "An old building has collapsed in Chandni Chowk. People are trapped under "
               "the rubble and we can hear them shouting.",
        "answers": {"victims": "We think four or five people are under it.",
                    "location": "Chandni Chowk, near the main bazaar.",
                    "hazards": "The rest of the wall looks like it will come down."},
        "must_dispatch_ambulance": True,
        "why": "TRAPPED is the exact phrase stress_test caught returning False on 9 August.",
    },
    {
        "name": "Stabbing at Sarojini Nagar market",
        "voice": "Zira",
        "say": "There has been a fight at Sarojini Nagar market and a man has been stabbed. "
               "He is bleeding a lot and lying on the ground.",
        "answers": {"victims": "One man has been stabbed.",
                    "location": "Sarojini Nagar market, near the clothes shops.",
                    "hazards": "The men who did it are still here."},
        "must_dispatch_ambulance": True,
        "must_dispatch_police": True,
        "why": "c6940c2's shape in English: a crime WITH a casualty needs both.",
    },
    {
        "name": "Gas smell, Karol Bagh market, nobody hurt",
        "voice": "David",
        "say": "There is a strong smell of gas in the market at Karol Bagh. Nobody is hurt "
               "but the shopkeepers are all coming outside.",
        "answers": {"victims": "Nobody is injured, we all came out.",
                    "location": "Karol Bagh main market.",
                    "hazards": "Smell of gas, we think a cylinder is leaking."},
        "must_dispatch_fire": True,
        "why": "An explicit denial. Withholding the ambulance here is CORRECT and is the "
               "only case in this file where that is true — but the engine must still roll.",
    },
    {
        "name": "Panicking caller, barely any detail, Saket",
        "voice": "Zira",
        "say": "Please come quickly, something has happened, it is very bad, we are in "
               "Saket. Please hurry.",
        "answers": {"victims": "I think two people are hurt.",
                    "location": "Saket, near the district centre.",
                    "hazards": "I don't know."},
        "must_dispatch_ambulance": True,
        "why": "Almost no content in the first utterance. This measures whether the "
               "question planner can recover a dispatchable incident from panic.",
    },
]


def run_call(sc: dict) -> dict:
    fails: list[str] = []
    print("=" * 78)
    print(f"CALL: {sc['name']}   (voice: Microsoft {sc['voice']})")
    print("=" * 78)
    print(f"  probing  : {sc['why']}")

    wav = pt.say_to_wav(sc["say"], sc["voice"])
    heard = app.transcribe_audio(wav)
    print(f"  SPOKEN   : {sc['say']}")
    print(f"  WHISPER  : {heard!r}")
    if app.is_junk_transcript(heard) or len(heard.split()) < 4:
        return {"name": sc["name"], "fails": ["Whisper produced nothing usable"]}

    ex = app.extract_from_text(heard, ENGINE)
    print(f"\n  AGENT 1  type={ex.get('type')}  severity={ex.get('severity')}  "
          f"victims={ex.get('victims')}  injured={ex.get('injured')!r}")
    print(f"           location={ex.get('location')!r}")
    print(f"           services={ex.get('services')}  hazards={ex.get('hazards')}")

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
          f"victims={ex.get('victims')}  injured={ex.get('injured')!r}")
    print(f"           location={ex.get('location')!r}")

    d = app.rule_based_dispatch(ex)
    print(f"\n  AGENT 2  ambulance={d['ambulance']}  police={d['pcr']}  "
          f"fire={d['fire_engine']}")

    if sc.get("expect_type") and ex.get("type") != sc["expect_type"]:
        fails.append(f"type={ex.get('type')!r}, expected {sc['expect_type']!r}")
    # The safety assertions. Under-triage is the error that kills, so these are one-sided:
    # an extra vehicle is never failed here, a missing one always is.
    if sc.get("must_dispatch_ambulance") and d["ambulance"] < 1:
        fails.append("NO AMBULANCE — a hurt person got no medical help")
    if sc.get("must_dispatch_police") and d["pcr"] < 1:
        fails.append("NO POLICE — a violent crime got no police response")
    if sc.get("must_dispatch_fire") and d["fire_engine"] < 1:
        fails.append("NO FIRE ENGINE — a gas leak got no engine")

    # Location is reported, not asserted. A zone the geo-engine cannot match is a real
    # finding, but failing the call for it would hide the dispatch result underneath.
    zone = None
    try:
        import fleet_dispatcher as fleet
        fd = fleet.get_dispatcher()
        disp = fd.dispatch_for(str(ex.get("location") or ""), max(1, int(d["ambulance"])))
        if disp is not None:
            zone = disp.zone.name
            lead = disp.lead
            print(f"  FLEET    zone={zone!r}  confident={disp.zone.confident}")
            if lead is not None:
                print(f"           lead={lead.unit} from {lead.base_name}  "
                      f"eta={lead.eta_min:.1f} min  units={len(disp.assignments)}")
            print(f"           30-min chain closes: {disp.meets_standard}")
        else:
            print(f"  FLEET    location {ex.get('location')!r} matched NO zone")
    except Exception as exc:                              # noqa: BLE001
        print(f"  FLEET    unavailable: {type(exc).__name__}: {exc}")

    print(f"\n  RESULT: {'PASS' if not fails else 'FAIL'}")
    for f in fails:
        print(f"    !! {f}")
    print()
    return {"name": sc["name"], "fails": fails, "zone": zone}


def main() -> int:
    pt._preflight()
    print("=" * 78)
    print("  SPOKEN DELHI CALLS THE SYSTEM HAS NOT BEEN TUNED ON")
    print("=" * 78)
    print("  Clean en-US TTS, not a real caller. Favourable audio; a real 112 line is worse.\n")

    results = [run_call(sc) for sc in CALLS]

    print("=" * 78)
    print("  SUMMARY")
    print("=" * 78)
    bad = 0
    for r in results:
        mark = "PASS" if not r["fails"] else "FAIL"
        if r["fails"]:
            bad += 1
        print(f"  {mark}  {r['name']:44} zone={r.get('zone')!r}")
        for f in r["fails"]:
            print(f"          !! {f}")
    print(f"\n  {len(results) - bad}/{len(results)} calls dispatched correctly")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
