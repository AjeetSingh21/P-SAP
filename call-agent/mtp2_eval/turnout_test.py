"""The ETA an operator sees must include the time the ambulance takes to LEAVE.

WHY THIS EXISTS
---------------
`tt_base_to_zone.npy` is `turnout + distance x slope`, and step3 fitted `turnout` to zero -
6.6e-22 minutes, the lower bound of its [0,5] box. So every ETA read from that matrix is
pure travel, and the console has been telling dispatchers an ambulance arrives about two
minutes before it can.

Real Delhi CATS runs record a median pre-travel delay of 2.18 minutes over 170,913
dispatches (`datasets/ambulance-2018.xlsx`). That is what `TURNOUT_MIN` carries.

WHAT THIS GUARDS
----------------
Check 3 is the one that matters. The 8 pipeline scenarios all clear the 30-minute standard
with room to spare, so the existing gates pass identically with or without this change -
they cannot tell if it is reverted, doubled, or applied with the wrong sign. VASANT VIHAR
can: it closes the chain on travel alone and misses it once mobilisation counts.

    call-agent\\.venv\\Scripts\\python.exe call-agent\\mtp2_eval\\turnout_test.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "frontend"))

import fleet_dispatcher as fleet  # noqa: E402

# A zone that meets the 30-minute standard on travel alone and misses it with
# mobilisation counted. One of 15 such zones measured across all 174 on 2026-08-07;
# see docs/superpowers/specs/2026-08-07-ambulance-turnout-in-eta-design.md
BOUNDARY_ZONE = "VASANT VIHAR"

SAMPLE = 25          # zones to check for the arithmetic; all zones are checked for selection


def main() -> int:
    ok_build, why = fleet.check_requirements()
    if not ok_build:
        print(f"  cannot run - {why}")
        return 2

    d = fleet.get_dispatcher()
    zones = d.zone_options()
    fails: list[str] = []

    # --- 1. the ETA carries mobilisation, and travel is still reported separately -----
    print("=" * 78)
    print("  1. eta_min = travel_min + TURNOUT_MIN, and travel_min is the raw matrix value")
    print("=" * 78)
    # Pin the constant itself, not just its use below. Every check in this file compares
    # TURNOUT_MIN against itself, so an upward "correction" (e.g. someone rounding it to
    # 2.5) would pass all of them silently. 2.18 is the median pre-travel delay measured
    # over 170,913 real Delhi CATS dispatches - see
    # docs/analysis-2026-07/AMBULANCE_2018_FINDINGS.md.
    const_good = abs(fleet.TURNOUT_MIN - 2.18) < 1e-9
    if not const_good:
        fails.append(f"TURNOUT_MIN = {fleet.TURNOUT_MIN} (expected 2.18)")
    print(f"  {'PASS' if const_good else 'FAIL'}  TURNOUT_MIN == 2.18")
    for zone_id, name in zones[:SAMPLE]:
        disp = d.dispatch(zone_id, 1)
        a = disp.lead
        if a is None:
            continue
        raw = float(d.tt[a.base_id, zone_id])
        good = (abs(a.travel_min - raw) < 1e-9
                and abs(a.eta_min - (raw + fleet.TURNOUT_MIN)) < 1e-9)
        if not good:
            fails.append(f"{name}: raw={raw:.4f} travel_min={a.travel_min:.4f} "
                         f"eta_min={a.eta_min:.4f} (expected eta {raw + fleet.TURNOUT_MIN:.4f})")
        print(f"  {'PASS' if good else 'FAIL'}  {name:<28} "
              f"travel {a.travel_min:5.1f} + {fleet.TURNOUT_MIN:.2f} = eta {a.eta_min:5.1f}")

    # --- 2. selection is unchanged ---------------------------------------------------
    # Turnout is a constant added to every base->zone pair, so argsort cannot move and
    # the lead unit must still come from the nearest STAFFED base by RAW travel time.
    print("\n" + "=" * 78)
    print("  2. the lead base is still the nearest staffed base by raw travel time")
    print("=" * 78)
    staffed = np.where(d.alloc > 0)[0]
    moved = 0
    for zone_id, name in zones:
        disp = d.dispatch(zone_id, 1)
        if disp.lead is None:
            continue
        want = int(staffed[np.argmin(d.tt[staffed, zone_id])])
        if disp.lead.base_id != want:
            moved += 1
            fails.append(f"{name}: lead base {disp.lead.base_id}, nearest staffed is {want}")
    print(f"  {'PASS' if moved == 0 else 'FAIL'}  {len(zones)} zones checked, "
          f"{moved} changed base")

    # --- 3. the boundary zone now misses the standard --------------------------------
    print("\n" + "=" * 78)
    print(f"  3. {BOUNDARY_ZONE} meets the standard on travel alone, misses it with turnout")
    print("=" * 78)
    match = [zid for zid, nm in zones if nm == BOUNDARY_ZONE]
    if not match:
        fails.append(f"{BOUNDARY_ZONE} is not a zone in this build")
        print(f"  FAIL  {BOUNDARY_ZONE} not found")
    else:
        disp = d.dispatch(match[0], 1)
        a = disp.lead
        travel_only = a.travel_min + fleet.ON_SCENE_MIN + disp.hospital_min
        good = travel_only <= fleet.TOTAL_BUDGET_MIN and not disp.meets_standard
        if not good:
            fails.append(f"{BOUNDARY_ZONE}: travel-only total {travel_only:.1f}, "
                         f"with turnout {disp.total_min:.1f}, meets_standard="
                         f"{disp.meets_standard} (wanted <=30 and False)")
        print(f"  {'PASS' if good else 'FAIL'}  travel-only {travel_only:.1f} min (<=30), "
              f"with mobilisation {disp.total_min:.1f} min -> "
              f"{'MEETS' if disp.meets_standard else 'MISSES'}")

    # --- 4. chain() splits into exactly 4 legs, Mobilise first, and they sum to total_min
    print("\n" + "=" * 78)
    print("  4. chain() is Mobilise + 3 legs, in order, summing back to total_min")
    print("=" * 78)
    match4 = [zid for zid, nm in zones if nm == BOUNDARY_ZONE]
    chain_zone = match4[0] if match4 else zones[0][0]
    disp4 = d.dispatch(chain_zone, 1)
    if disp4.lead is None:
        fails.append("check 4: no dispatch available to check chain() against")
        print("  FAIL  no lead assignment to check chain() against")
    else:
        # This guards against a specific regression: if ("Base -> scene", self.driving_only)
        # in chain() is ever "simplified" to self.travel_to_scene, mobilisation would be
        # counted twice - once as its own leg, once folded into the driving leg - and the
        # four displayed legs would sum to total_min + TURNOUT_MIN instead of total_min.
        # No other gate in this project would notice.
        legs = disp4.chain()
        legs_sum = sum(v for _, v in legs)
        good = (len(legs) == 4
                and legs[0][0] == "Mobilise"
                and abs(legs_sum - disp4.total_min) < 1e-9)
        if not good:
            fails.append(f"chain(): len={len(legs)} legs[0]={legs[0][0] if legs else None} "
                         f"sum={legs_sum:.4f} total_min={disp4.total_min:.4f}")
        print(f"  {'PASS' if good else 'FAIL'}  len(legs)={len(legs)}, "
              f"legs[0]={legs[0][0]!r}, sum(legs)={legs_sum:.2f} == "
              f"total_min={disp4.total_min:.2f}")

    print("\n" + "=" * 78)
    if fails:
        print(f"  {len(fails)} FAILURE(S)")
        for f in fails[:20]:
            print(f"    - {f}")
        return 1
    print("  All turnout checks pass - the ETA carries mobilisation, "
          "and no ambulance changed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
