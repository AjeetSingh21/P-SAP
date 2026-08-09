"""Every ambulance's road time must describe the base IT is leaving from.

WHY THIS EXISTS
---------------
`leg_coords` resolved `disp.lead.base_id` and nothing else, so `annotate_legs` described one
vehicle leaving one base. When the units table gained a "By road" column, that single figure
was written against every row — a second ambulance coming from a station on the other side
of the city was shown the lead's drive time.

That is the failure this project keeps meeting: not a crash, not a blank, but a plausible
number in the wrong place. An operator reading a 4-minute road ETA beside AMB-120 has no way
to know it was measured from AMB-042's garage.

So the property under test is per-unit resolution: dispatch several ambulances, confirm the
optimizer really drew them from different bases, and assert each one's leg starts at its own.
A regression to lead-only shows up as identical coordinates across units, which is check 2.

The router is never contacted. A stub keyed on the ORIGIN coordinate returns a distinct
distance per base, so "which base did this leg start from" is readable straight off the
result.

    call-agent\\.venv\\Scripts\\python.exe call-agent\\mtp2_eval\\road_perunit_test.py
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "frontend"))

import fleet_dispatcher as fleet  # noqa: E402
import road_eta  # noqa: E402

# Somewhere the optimizer will need several ambulances, so they come from several bases.
LOCATION = "Connaught Place"
N_UNITS = 3


def stub_minutes(a, b):
    """Distance encodes the ORIGIN, so a leg's starting base is readable from the answer."""
    if a is None or b is None:
        return None
    return road_eta.Leg(minutes=round(a[0] * 10 % 17, 3), km=round(a[1] * 10 % 13, 3))


def main() -> int:
    fails: list[str] = []
    saved = os.environ.get("PSAP_ROAD_ETA")
    os.environ["PSAP_ROAD_ETA"] = "1"
    real_minutes = road_eta.minutes
    road_eta.minutes = stub_minutes                       # type: ignore[assignment]
    try:
        ready, msg = fleet.check_requirements()
        if not ready:
            print(f"  cannot run: {msg}")
            return 2
        fd = fleet.get_dispatcher()
        disp = fd.dispatch_for(LOCATION, N_UNITS)
        if disp is None or len(disp.assignments) < 2:
            print(f"  cannot run: {LOCATION!r} produced "
                  f"{0 if disp is None else len(disp.assignments)} assignments, need >= 2")
            return 2

        bases = [a.base_id for a in disp.assignments]
        print("=" * 78)
        print(f"  {len(disp.assignments)} units for {disp.zone.name}")
        print("=" * 78)
        for a in disp.assignments:
            print(f"    {a.unit:16} base {a.base_id:>4}  {a.base_name}")

        print("\n" + "=" * 78)
        print("  1. each unit's leg starts at ITS OWN base")
        print("=" * 78)
        base_xy = {}
        for a in disp.assignments:
            pts = fd.leg_coords(disp, a)
            base_xy[a.unit] = pts.get("base")
            row = fd.bases.loc[fd.bases["base_id"] == int(a.base_id)]
            want = (float(row.iloc[0]["lat"]), float(row.iloc[0]["lon"])) if len(row) else None
            ok = pts.get("base") == want
            if not ok:
                fails.append(f"{a.unit}: leg starts at {pts.get('base')!r}, but base "
                             f"{a.base_id} is at {want!r}")
            print(f"  {'PASS' if ok else 'FAIL'}  {a.unit:16} -> {pts.get('base')!r}")

        print("\n" + "=" * 78)
        print("  2. units from different bases do not share one origin")
        print("=" * 78)
        # The regression this test exists for: lead-only resolution makes every one of these
        # identical. Only meaningful when the optimizer actually used more than one base.
        distinct_bases = len(set(bases))
        distinct_xy = len({v for v in base_xy.values() if v is not None})
        if distinct_bases < 2:
            print(f"  SKIP  all {len(bases)} units came from one base — nothing to separate")
        else:
            ok = distinct_xy == distinct_bases
            if not ok:
                fails.append(f"{distinct_bases} distinct bases collapsed to {distinct_xy} "
                             f"distinct coordinates — legs are still resolving the lead")
            print(f"  {'PASS' if ok else 'FAIL'}  {distinct_bases} bases -> "
                  f"{distinct_xy} distinct origins")

        print("\n" + "=" * 78)
        print("  3. unit_road_times gives one annotation per assignment, in order")
        print("=" * 78)
        got = fd.unit_road_times(disp)
        ok_len = len(got) == len(disp.assignments)
        if not ok_len:
            fails.append(f"unit_road_times returned {len(got)} for "
                         f"{len(disp.assignments)} assignments")
        print(f"  {'PASS' if ok_len else 'FAIL'}  {len(got)} annotations for "
              f"{len(disp.assignments)} units")

        if ok_len and distinct_bases >= 2:
            # The stub encodes the origin in the distance, so two units from different bases
            # must not report the same road_km.
            kms = [g.get("road_km") for g in got]
            by_base = {}
            for a, g in zip(disp.assignments, got):
                by_base.setdefault(a.base_id, set()).add(g.get("road_km"))
            ok_dist = len({k for k in kms if k is not None}) >= 2
            if not ok_dist:
                fails.append(f"every unit reported the same road_km {kms!r} despite "
                             f"{distinct_bases} distinct bases")
            print(f"  {'PASS' if ok_dist else 'FAIL'}  road_km varies by base: {kms!r}")
            for bid, vals in by_base.items():
                ok_b = len(vals) == 1
                if not ok_b:
                    fails.append(f"base {bid} produced inconsistent road_km {vals!r}")
                print(f"  {'PASS' if ok_b else 'FAIL'}  base {bid:>4} consistent: {vals!r}")

        print("\n" + "=" * 78)
        print("  4. the hospital leg is the same for every unit")
        print("=" * 78)
        # Scene -> hospital does not depend on which ambulance attends, so it must not
        # silently vary. If it does, the scene coordinate is being resolved per-unit too.
        hosp = {g.get("road_hospital_km") for g in got}
        ok_h = len(hosp) <= 1
        if not ok_h:
            fails.append(f"the scene->hospital leg differs between units: {hosp!r}")
        print(f"  {'PASS' if ok_h else 'FAIL'}  hospital leg {hosp!r}")

        print("\n" + "=" * 78)
        print("  5. neither app builds its own per-unit loop")
        print("=" * 78)
        for name in ("console/session.py", "frontend/streamlit_app.py"):
            src = (Path(__file__).resolve().parents[1] / name).read_text(encoding="utf-8")
            ok_s = "unit_road_times" in src and "road_eta.minutes(" not in src
            if not ok_s:
                fails.append(f"{name} does not go through unit_road_times — that is the "
                             f"mirror this test exists to prevent")
            print(f"  {'PASS' if ok_s else 'FAIL'}  {name}")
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
    print("  Every unit's road time is measured from the base that unit is leaving.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
