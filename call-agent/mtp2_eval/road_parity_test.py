"""The console and the Streamlit app must quote the same road numbers.

WHY THIS EXISTS
---------------
These two files carry mirrored logic by hand, and it has drifted twice. `session.py`'s own
docstring says "If the gates ever change in `streamlit_app.py`, they must change here too",
which is a comment doing a test's job. The injury gate landed in one before the other and
the difference was measured in ambulances.

Road ETAs were about to become the third mirrored pair. Instead `road_eta.annotate_legs`
is the single implementation and both apps call it. This test pins that: same points in,
same numbers out, and neither app computing its own.

The router is never contacted here. `annotate_legs` is driven through a stub so the test is
hermetic and runs in the twenty-second band of the suite.

    call-agent\\.venv\\Scripts\\python.exe call-agent\\mtp2_eval\\road_parity_test.py
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "frontend"))

import road_eta  # noqa: E402

# Real Delhi coordinates, inside the bbox `_valid` enforces.
PTS = {"base": (28.6139, 77.2090), "scene": (28.5355, 77.3910), "hospital": (28.5672, 77.2100)}
TURNOUT = 2.18

# What the stub router returns for any leg. Distinct numbers so a swapped leg is visible.
STUB = {("base", "scene"): road_eta.Leg(minutes=9.0, km=7.5),
        ("scene", "hospital"): road_eta.Leg(minutes=6.0, km=4.25)}


def stub_minutes(a, b):
    if a == PTS["base"] and b == PTS["scene"]:
        return STUB[("base", "scene")]
    if a == PTS["scene"] and b == PTS["hospital"]:
        return STUB[("scene", "hospital")]
    return None


def main() -> int:
    fails: list[str] = []
    saved = os.environ.get("PSAP_ROAD_ETA")
    os.environ["PSAP_ROAD_ETA"] = "1"
    real_minutes = road_eta.minutes
    road_eta.minutes = stub_minutes                       # type: ignore[assignment]
    try:
        got = road_eta.annotate_legs(PTS, TURNOUT)

        print("=" * 78)
        print("  the fields, and what each one means")
        print("=" * 78)
        # road_eta_min carries turnout because the modelled eta_min does; road_hospital_min
        # does NOT, because the vehicle is already moving by then. turnout_test.py guards
        # the same asymmetry on the modelled side and it is easy to break here.
        want = {"road_travel_min": 9.0, "road_eta_min": 9.0 + TURNOUT, "road_km": 7.5,
                "road_hospital_min": 6.0, "road_hospital_km": 4.25}
        for key, expect in want.items():
            ok = abs(float(got.get(key, -999)) - expect) < 0.05
            if not ok:
                fails.append(f"{key}: got {got.get(key)!r}, wanted {expect}")
            print(f"  {'PASS' if ok else 'FAIL'}  {key:22} = {got.get(key)!r}")

        ok_src = "road_source" in got
        if not ok_src:
            fails.append("road_source missing — the operator cannot tell which router answered")
        print(f"  {'PASS' if ok_src else 'FAIL'}  road_source present")

        print("\n" + "=" * 78)
        print("  a leg the router cannot answer costs that leg only")
        print("=" * 78)
        partial = road_eta.annotate_legs({"base": PTS["base"], "scene": PTS["scene"],
                                          "hospital": None}, TURNOUT)
        ok_p = "road_eta_min" in partial and "road_hospital_min" not in partial
        if not ok_p:
            fails.append(f"a missing hospital cost the scene leg too: {partial!r}")
        print(f"  {'PASS' if ok_p else 'FAIL'}  no hospital -> scene leg survives")

        print("\n" + "=" * 78)
        print("  switched off, nothing is reported at all")
        print("=" * 78)
        os.environ["PSAP_ROAD_ETA"] = "0"
        off = road_eta.annotate_legs(PTS, TURNOUT)
        ok_off = off == {}
        if not ok_off:
            fails.append(f"disabled but returned {off!r}")
        print(f"  {'PASS' if ok_off else 'FAIL'}  disabled -> {off!r}")
        os.environ["PSAP_ROAD_ETA"] = "1"

        print("\n" + "=" * 78)
        print("  neither app computes its own road numbers")
        print("=" * 78)
        # A future edit that reintroduces a hand-mirrored copy shows up as one of these
        # files calling road_eta.minutes directly again.
        for name in ("console/session.py", "frontend/streamlit_app.py"):
            src = (Path(__file__).resolve().parents[1] / name).read_text(encoding="utf-8")
            ok_s = "road_eta.minutes(" not in src
            if not ok_s:
                fails.append(f"{name} calls road_eta.minutes directly — that is the mirror "
                             f"this task removed; call annotate_legs instead")
            print(f"  {'PASS' if ok_s else 'FAIL'}  {name} delegates")
    finally:
        road_eta.minutes = real_minutes                   # type: ignore[assignment]
        if saved is None:
            os.environ.pop("PSAP_ROAD_ETA", None)
        else:
            os.environ["PSAP_ROAD_ETA"] = saved

    print("\n" + "=" * 78)
    if fails:
        print(f"  {len(fails)} FAILURE(S)")
        for f in fails:
            print(f"    - {f}")
        return 1
    print("  Road legs are computed once and quoted identically by both apps.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
