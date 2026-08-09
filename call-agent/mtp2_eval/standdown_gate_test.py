"""Does the dispatcher stand down when it KNOWS nobody is hurt — and only then?

WHY THIS EXISTS
---------------
Measured 8 August 2026 on 158 Bengaluru FIRs in which nobody was hurt (IPC 279, no
337/338/304A): the system withheld an ambulance in 48. 110 crews would roll to a
drunk-driving checkpoint.

The cause was one short-circuit. `extract_v2` derives services from type and "accident"
carries "ambulance", so in

    n("ambulance", "ambulance" in services or itype == "medical" or hurt)

the `or` returned before `hurt` was ever read. The injury gate could only withhold from
`crime`. The crosstab had no exceptions: 110/110 accidents dispatched, 0/48 crimes did.

The fix must NOT become "accident and hurt". `injured` is None wherever the cue table has
no vocabulary for the caller's script, and treating that as "nobody is hurt" would withhold
an ambulance from every call in that language — which is `c6940c2` ("A stabbing in Hindi
reported no injury, so no ambulance went") in a third language.

So the table below is the whole specification, and the None row is the safety-critical one.

    call-agent\\.venv\\Scripts\\python.exe call-agent\\mtp2_eval\\standdown_gate_test.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "frontend"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "console"))

import session  # noqa: E402
import streamlit_app  # noqa: E402

# (name, type, injured, victims, expect_ambulance)
CASES = [
    ("accident, known uninjured  -> STAND DOWN", "accident", False, 0, False),
    ("accident, known uninjured, victims named", "accident", False, 2, False),
    ("accident, cannot tell      -> send",       "accident", None,  1, True),
    ("accident, cannot tell, no victims",        "accident", None,  0, True),
    ("accident, injured reported -> send",       "accident", True,  1, True),
    ("medical, known uninjured   -> send",       "medical",  False, 0, True),
    ("fire, known uninjured      -> STAND DOWN", "fire",     False, 0, False),
    ("fire, injured reported     -> send",       "fire",     True,  1, True),
    ("crime, injured reported    -> send",       "crime",    True,  1, True),
    ("crime, known uninjured     -> stand down", "crime",    False, 1, False),
]

SERVICES = {"fire": ["ambulance", "fire_truck"], "accident": ["ambulance", "police"],
            "crime": ["police"], "medical": ["ambulance"]}


def incident(itype: str, injured, victims: int) -> dict:
    """`injured=None` is set EXPLICITLY, not omitted — the gate must treat a present None
    and an absent key the same way, and only one of those is under test here."""
    return {"type": itype, "severity": "high", "victims": victims,
            "services": list(SERVICES[itype]), "hazards": [], "injured": injured}


def main() -> int:
    fails: list[str] = []

    print("=" * 78)
    print("  the decision table — None must NEVER withhold")
    print("=" * 78)
    for name, itype, injured, victims, want in CASES:
        got = session._units_for(incident(itype, injured, victims))["ambulance"]
        ok = (got > 0) == want
        if not ok:
            fails.append(f"{name}: ambulance={got}, wanted {'>=1' if want else '0'}")
        print(f"  {'PASS' if ok else 'FAIL'}  {name:44} ambulance={got}")

    print("\n" + "=" * 78)
    print("  the two mirrored gates agree")
    print("=" * 78)
    disagree = 0
    for name, itype, injured, victims, _ in CASES:
        ex = incident(itype, injured, victims)
        a = session._units_for(ex)["ambulance"]
        b = streamlit_app.rule_based_dispatch(ex)["ambulance"]
        if a != b:
            disagree += 1
            fails.append(f"{name}: session={a} streamlit={b}")
    print(f"  {'PASS' if disagree == 0 else 'FAIL'}  {len(CASES)} cases, "
          f"{disagree} disagreements between session.py and streamlit_app.py")

    print("\n" + "=" * 78)
    if fails:
        print(f"  {len(fails)} FAILURE(S)")
        for f in fails:
            print(f"    - {f}")
        return 1
    print(f"  All {len(CASES)} gate checks pass, and both gates agree.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
