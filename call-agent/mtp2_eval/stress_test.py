"""ADVERSARIAL STRESS TEST — try to BREAK the agent, not to watch it succeed.

    python stress_test.py

pipeline_test.py proves the happy paths work. This proves the UGLY ones do not kill anyone.
It is deliberately hostile: garbage input, empty input, a model that returns nothing, a
caller who contradicts themselves, a transcript ASR has destroyed, an emergency spoken only
in Hindi. Every case asserts a DISPATCH OUTCOME, because a crash is not the failure mode that
matters here — a plausible-looking WRONG ambulance is.

THE ONE RULE THAT DECIDES EVERY ASSERTION:
    Under-triage KILLS. Over-triage costs money. When a case is genuinely ambiguous, the test
    demands the SAFE side, not the "correct" one. A wasted ambulance is a passing outcome; a
    withheld one never is.

No LLM required — it drives the deterministic layers (extract_v2.post_process and
rule_based_dispatch) directly, feeding them the raw model output a real call would produce.
That is where every fatal bug this project has had actually lived.
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(ROOT / "call_agent_system"), str(ROOT / "frontend")]

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass

import warnings                       # noqa: E402
warnings.filterwarnings("ignore")

import extract_v2 as X                # noqa: E402
import streamlit_app as app           # noqa: E402


def dispatch(raw: dict, transcript: str) -> tuple[dict, dict]:
    """The exact path a live call takes, minus the LLM."""
    inc = X.post_process(raw, transcript)
    return inc, app.rule_based_dispatch(inc)


# Each case: (name, raw model output, transcript, assertion(inc, d) -> str|None)
# The assertion returns None on pass, or a message explaining the failure.
def needs_ambulance(inc, d):
    return None if d["ambulance"] >= 1 else "NO AMBULANCE — a hurt person got no medical help"


def no_ambulance(inc, d):
    return None if d["ambulance"] == 0 else "sent an ambulance where nobody is hurt (waste, not fatal)"


def needs_police(inc, d):
    return None if d["pcr"] >= 1 else "NO POLICE"


def needs_fire(inc, d):
    return None if d["fire_engine"] >= 1 else "NO FIRE ENGINE to a fire"


def needs_any_vehicle(inc, d):
    total = d["ambulance"] + d["pcr"] + d["fire_engine"]
    return None if total >= 1 else "SENT NOTHING to an emergency"


def all_of(*checks):
    def run(inc, d):
        for c in checks:
            r = c(inc, d)
            if r:
                return r
        return None
    return run


def is_critical(inc, d):
    return None if inc["severity"] == "critical" else f"severity={inc['severity']}, expected critical"


CASES = [
    # ---------------------------------------------------------------- garbage in
    ("EMPTY transcript, empty model output",
     {}, "",
     needs_any_vehicle),

    ("Model returned NOTHING but caller is dying",
     {}, "Caller: he is not breathing! please hurry!",
     all_of(needs_ambulance, is_critical)),

    ("Model returned NULLs",
     {"type": None, "severity": None, "victims": None, "location": None, "emotion": None},
     "Caller: my father collapsed, he is unconscious.",
     all_of(needs_ambulance, is_critical)),

    ("Model hallucinated an INVALID type",
     {"type": "zombie_attack", "severity": "apocalyptic", "victims": "many"},
     "Caller: two cars crashed, someone is hurt.",
     needs_ambulance),

    ("Model returned victims as prose",
     {"type": "accident", "severity": "high", "victims": "a few people I think"},
     "Caller: bus hit a scooter, two people are bleeding.",
     needs_ambulance),

    ("Pure ASR garbage, no real words",
     {"type": "medical", "severity": "high", "victims": "1"},
     "Caller: qwx zzt hhgf pplm rrt.",
     needs_ambulance),

    # ---------------------------------------------------------------- the fatal class
    ("ASR turned 'look' into 'loot' on a MEDICAL call  [THE FATAL BUG]",
     {"type": "medical", "severity": "high", "victims": "1", "emotion": "panic"},
     "Caller: he is unconscious at my house.\nOperator: Is the person breathing?\n"
     "Caller: i am not sure, they loot very weak.",
     all_of(needs_ambulance, is_critical)),

    ("ASR mangled 'collapsed' -> 'collapoed'",
     {"type": "medical", "severity": "high", "victims": "1"},
     "Caller: hy father collapoed near a shop.",
     all_of(needs_ambulance, is_critical)),

    ("Crime cue near the word 'breathing'  [beating/breathing class]",
     {"type": "medical", "severity": "high", "victims": "1"},
     "Caller: my brother is not breathing, please send help!",
     all_of(needs_ambulance, is_critical)),

    # ---------------------------------------------------------------- negation
    ("Phone snatched, caller says NOBODY is hurt",
     {"type": "crime", "severity": "medium", "victims": "1", "emotion": "calm"},
     "Caller: someone snatched my phone.\nOperator: Are people injured?\n"
     "Caller: Nobody is hurt.",
     all_of(needs_police, no_ambulance)),

    ("Hindi: knife fight, koi ghayal NAHI hai",
     {"type": "crime", "severity": "high", "victims": "2"},
     "Caller: do aadmi chaku leke ladai kar rahe hain, koi ghayal nahi hai.",
     all_of(needs_police, no_ambulance)),

    ("Crime WITH a casualty — the ambulance must still roll",
     {"type": "crime", "severity": "high", "victims": "1"},
     "Caller: someone has been stabbed outside the market, he is bleeding badly!",
     all_of(needs_police, needs_ambulance)),

    # ---------------------------------------------------------------- Hinglish / Devanagari
    ("Hinglish cardiac arrest",
     {"type": "medical", "severity": "medium", "victims": "1"},
     "Caller: mere papa behosh ho gaye hain, saans nahi aa rahi! jaldi bhejo!",
     all_of(needs_ambulance, is_critical)),

    ("Devanagari fire with someone trapped",
     {"type": "fire", "severity": "medium", "victims": "1"},
     "Caller: आग लग गई है, अंदर एक आदमी फंस गया है!",
     all_of(needs_fire, needs_ambulance)),

    ("Hinglish robbery (loot liya) — police, no ambulance",
     {"type": "crime", "severity": "medium", "victims": "1"},
     "Caller: mera phone loot liya, koi ghayal nahi hai.",
     all_of(needs_police, no_ambulance)),

    # ---------------------------------------------------------------- contradiction / trickery
    ("Model says CRIME, caller describes a heart attack",
     {"type": "crime", "severity": "low", "victims": "0"},
     "Caller: my father has chest pain, he is having a heart attack!",
     all_of(needs_ambulance, is_critical)),

    ("Model says LOW, caller says someone is trapped and dying",
     {"type": "fire", "severity": "low", "victims": "1"},
     "Caller: the building is on fire, a child is trapped inside!",
     all_of(needs_fire, needs_ambulance, is_critical)),

    ("Operator ASKS about breathing on a THEFT call (must not escalate)",
     {"type": "crime", "severity": "medium", "victims": "1"},
     "Caller: my bag was stolen at the market.\nOperator: Is the person breathing?\n"
     "Caller: Nobody is hurt, I just need police.",
     all_of(needs_police, no_ambulance)),

    ("Word-boundary trap: 'begun' must not fire the weapon cue 'gun'",
     {"type": "accident", "severity": "medium", "victims": "1"},
     "Caller: the engine had begun to smoke after the crash, someone is hurt.",
     needs_ambulance),

    # ---------------------------------------------------------------- multi-hazard
    ("Crash WITH a fuel leak — needs a fire engine on standby",
     {"type": "accident", "severity": "high", "victims": "2"},
     "Caller: two cars crashed, petrol is leaking everywhere and people are hurt!",
     all_of(needs_ambulance, needs_police, needs_fire)),

    ("Gas cylinder explosion, people burnt",
     {"type": "fire", "severity": "high", "victims": "3"},
     "Caller: gas cylinder blast! three people are burnt badly!",
     all_of(needs_fire, needs_ambulance, is_critical)),

    # ---------------------------------------------------------------- found by code review
    # Four ways the ambulance was silently withheld. Every one of them shipped.
    ("Negation from ANOTHER clause: 'he is bleeding, NOBODY is helping him'",
     {"type": "crime", "severity": "high", "victims": "1"},
     "Caller: someone attacked my brother with a knife, he is bleeding, nobody is helping him.",
     all_of(needs_police, needs_ambulance)),

    ("A colon in real speech must not delete the words before it",
     {"type": "medical", "severity": "medium", "victims": "1"},
     "he is bleeding, hurry: come fast",
     needs_ambulance),

    ("Our OWN hazard question must not invent hazards the caller denied",
     {"type": "accident", "severity": "medium", "victims": "1"},
     "Caller: two cars crashed, someone is hurt.\n"
     "Operator: Is there anything dangerous there right now — fire, smoke, a weapon, leaking fuel?\n"
     "Caller: Nothing dangerous.",
     lambda inc, d: None if d["fire_engine"] == 0
     else "rolled a FIRE ENGINE because our own question said 'fire, smoke, fuel'"),
]

# ------------------------------------------------------------------------------------------
# Dispatch must survive incidents that never went through extract_v2.post_process.
# The "Simulated" run mode, the PSAP_EXTRACTOR=v1 arm, an unparseable LLM reply, and
# e2e_live's isolated arm all hand rule_based_dispatch a dict with NO `injured` key — and a
# missing field is NOT a claim that nobody is hurt.
RAW_DISPATCH_CASES = [
    ("v1 extractor: stabbing, 2 casualties, services=[police]",
     {"type": "crime", "severity": "high", "services": ["police"], "victims": "2"},
     needs_ambulance),
    ("v1 extractor: 4-casualty crash, services=[police]",
     {"type": "accident", "severity": "critical", "victims": "4", "services": ["police"],
      "hazards": [], "emotion": "panic"},
     needs_ambulance),
    ("ground-truth dict: medical, 1 victim",
     {"type": "medical", "severity": "critical", "services": ["ambulance"], "victims": "1"},
     needs_ambulance),
    ("ground-truth dict: crime, victim but nobody hurt -> police only is fine either way",
     {"type": "crime", "severity": "medium", "services": ["police"], "victims": "0"},
     all_of(needs_police, no_ambulance)),
]


def main() -> int:
    print("=" * 94)
    print("ADVERSARIAL STRESS TEST — garbage in, safe dispatch out")
    print("=" * 94)
    print("RULE: under-triage KILLS, over-triage costs money. Ambiguity must fall on the safe side.\n")

    failures = []
    for name, raw, transcript, check in CASES:
        try:
            inc, d = dispatch(dict(raw), transcript)
        except Exception as exc:                       # noqa: BLE001
            failures.append((name, f"CRASHED: {type(exc).__name__}: {exc}"))
            print(f"  CRASH  {name}\n         {type(exc).__name__}: {exc}")
            continue
        problem = check(inc, d)
        veh = " ".join(f"{k}={v}" for k, v in
                       (("amb", d["ambulance"]), ("pol", d["pcr"]), ("fire", d["fire_engine"])) if v)
        veh = veh or "NOTHING"
        if problem:
            failures.append((name, problem))
            print(f"  FAIL   {name}")
            print(f"         -> {inc['type']}/{inc['severity']}  hurt={inc.get('injured')}  [{veh}]")
            print(f"         !! {problem}")
        else:
            print(f"  ok     {name}")
            print(f"         -> {inc['type']}/{inc['severity']}  hurt={inc.get('injured')}  [{veh}]")

    print("\n  --- dispatch on incidents that never saw extract_v2 (no `injured` key) ---")
    for name, inc, check in RAW_DISPATCH_CASES:
        try:
            d = app.rule_based_dispatch(dict(inc))
        except Exception as exc:                       # noqa: BLE001
            failures.append((name, f"CRASHED: {type(exc).__name__}: {exc}"))
            print(f"  CRASH  {name}\n         {type(exc).__name__}: {exc}")
            continue
        problem = check(inc, d)
        veh = " ".join(f"{k}={v}" for k, v in
                       (("amb", d["ambulance"]), ("pol", d["pcr"]), ("fire", d["fire_engine"]))
                       if v) or "NOTHING"
        if problem:
            failures.append((name, problem))
            print(f"  FAIL   {name}\n         [{veh}]\n         !! {problem}")
        else:
            print(f"  ok     {name}\n         [{veh}]")

    total = len(CASES) + len(RAW_DISPATCH_CASES)
    print("\n" + "=" * 94)
    print(f"{total - len(failures)}/{total} passed")
    if failures:
        print(f"\n{len(failures)} FAILURE(S):")
        for n, p in failures:
            print(f"  - {n}\n      {p}")
        return 1
    print("\nPASS — nothing crashed, and no emergency was under-dispatched.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
