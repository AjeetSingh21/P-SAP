"""When is it legitimate for road ETAs to be ON without anyone asking?

WHY THIS EXISTS
---------------
Road ETAs have been implemented and off since 1f393b6, so nobody has seen them. The reason
they were off is real and must survive this change: using the PUBLIC router sends two Delhi
coordinates per call to a third party, and this project's headline promise is that
everything runs on your machine.

That reason does not apply to a router you host yourself. `PSAP_OSRM_URL` pointing at your
own instance IS the operator saying "nothing leaves my network" — there is no promise left
to protect and no reason to make them opt in twice.

So the default is three-state, and the case this test exists to pin is the LAST one: a
fresh clone with no local router must behave exactly as it does today. A regression there
would silently start shipping coordinates off-box for every user who never asked.

    call-agent\\.venv\\Scripts\\python.exe call-agent\\mtp2_eval\\road_enable_test.py
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "frontend"))

import road_eta  # noqa: E402

LOCAL = "http://localhost:5000"

# (name, PSAP_ROAD_ETA, PSAP_OSRM_URL, expect_enabled)
CASES = [
    ("fresh clone, nothing set          -> OFF", None, None, False),
    ("public router, not asked for      -> OFF", None, "http://router.project-osrm.org", False),
    ("own router configured             -> ON",  None, LOCAL, True),
    ("own router, explicitly disabled   -> OFF", "0", LOCAL, False),
    ("public router, explicitly enabled -> ON",  "1", None, True),
    ("explicit 1 beats everything       -> ON",  "1", LOCAL, True),
]


def apply(flag: str | None, url: str | None) -> None:
    for key, val in (("PSAP_ROAD_ETA", flag), ("PSAP_OSRM_URL", url)):
        if val is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = val


def main() -> int:
    fails: list[str] = []
    saved = {k: os.environ.get(k) for k in ("PSAP_ROAD_ETA", "PSAP_OSRM_URL")}

    print("=" * 78)
    print("  when road ETAs are on, and when they are not")
    print("=" * 78)
    try:
        for name, flag, url, want in CASES:
            apply(flag, url)
            got = road_eta.enabled()
            ok = got is want
            if not ok:
                fails.append(f"{name}: enabled()={got}, wanted {want}")
            print(f"  {'PASS' if ok else 'FAIL'}  {name:42} -> {got}")

        print("\n" + "=" * 78)
        print("  the operator-facing string never claims live traffic")
        print("=" * 78)
        # OSRM answers from a fixed speed profile. An operator who reads "live" here quotes
        # it in a review as though a traffic-aware map produced it.
        for flag, url in ((None, LOCAL), ("1", None), (None, None)):
            apply(flag, url)
            _on, why = road_eta.status()
            bad = [w for w in ("live traffic", "real-time", "realtime") if w in why.lower()]
            ok = not bad
            if not ok:
                fails.append(f"status() claims {bad} in: {why!r}")
            print(f"  {'PASS' if ok else 'FAIL'}  {why[:60]}")
    finally:
        for key, val in saved.items():
            if val is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = val

    print("\n" + "=" * 78)
    if fails:
        print(f"  {len(fails)} FAILURE(S)")
        for f in fails:
            print(f"    - {f}")
        return 1
    print(f"  All {len(CASES)} enable-policy checks pass.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
