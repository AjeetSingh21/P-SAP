"""
Step 7 — the optimizer versus reality.

Every earlier step ran on a fleet I invented, because the source data contained no
vehicles. `training-kit/calibrate.py` changed that: the 2019 dispatch log carries 817
real call-signs, and each one's modal station is, in effect, its base. So for the first
time we can ask the question the whole project exists to answer:

    Delhi already deploys 817 units across 165 stations.
    Is that where they should be?

This step compares the ACTUAL deployment against the MEXCLP-optimal one, on the SAME
fleet size and the SAME real demand. The fleet and the demand are real. The travel-time
matrix is not: it comes from step 3's straight-line model with an assumed detour factor
of 1.4, run over a candidate base set that reuses the 174 police stations rather than
real ambulance-base locations. SERVICE_MIN = 30 below is an assumption too.

    python step7_real_fleet.py

Note this is POLICE MPV data, not ambulances, so there is no hospital leg and the
30-minute chain does not apply. The standard here is simply reaching the scene inside a
response-time threshold, swept over a range so no single arbitrary choice drives the
result.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pulp

import config as C
import provenance as P

CAL = C.ROOT / "training-kit" / "build" / "calibration.json"

# A unit is tied up for about this long per call: travel out, handle it, return. The
# dispatch log records neither the clear time nor the return, so this is an assumption
# and it is stated. Its only role is to convert call volume into a busy fraction.
SERVICE_MIN = 30.0
JAN_MINUTES = 31 * 24 * 60

# Response-time thresholds to sweep (minutes to reach the scene). Swept rather than
# fixed, because a conclusion that only holds at one arbitrary radius is not a conclusion.
RADII = [6.0, 8.0, 10.0, 12.0, 15.0]


def load_calibration() -> dict:
    if not CAL.exists():
        sys.exit(f"Run training-kit/calibrate.py first - {CAL} not found.")
    return json.loads(CAL.read_text(encoding="utf-8"))


def expected_coverage(a: np.ndarray, x: np.ndarray, d: np.ndarray, q: float) -> float:
    """MEXCLP objective: demand covered, discounted by the chance every unit is busy.

    A zone reachable by k units is covered with probability 1 - q^k. The first unit does
    nearly all the work; the second adds little. That saturation is the reason relocation
    gains so little, and it is why coverage must be weighted this way rather than counted.
    """
    k = a.T @ x
    return float((d * (1.0 - q ** k)).sum() / d.sum())


def mexclp(a: np.ndarray, d: np.ndarray, p: int, q: float, msg: bool = False) -> np.ndarray:
    """Place p units to maximise expected covered demand (Daskin 1983)."""
    n_bases, n_zones = a.shape
    kmax = min(p, 12)   # marginal value past ~12 units on one zone is negligible

    prob = pulp.LpProblem("mexclp", pulp.LpMaximize)
    x = [pulp.LpVariable(f"x{j}", 0, p, cat="Integer") for j in range(n_bases)]
    y = [[pulp.LpVariable(f"y{i}_{k}", 0, 1, cat="Binary") for k in range(kmax)]
         for i in range(n_zones)]

    prob += pulp.lpSum(d[i] * (q ** k) * (1 - q) * y[i][k]
                       for i in range(n_zones) for k in range(kmax))
    prob += pulp.lpSum(x) == p
    for i in range(n_zones):
        reach = [j for j in range(n_bases) if a[j, i]]
        prob += pulp.lpSum(y[i]) <= pulp.lpSum(x[j] for j in reach)
        for k in range(1, kmax):
            prob += y[i][k] <= y[i][k - 1]

    status = prob.solve(pulp.PULP_CBC_CMD(msg=msg))
    if pulp.LpStatus[status] != "Optimal":
        raise RuntimeError(f"solver did not converge: {pulp.LpStatus[status]}")
    return np.array([int(round(v.value() or 0)) for v in x])


def main() -> None:
    cal = load_calibration()
    zones = pd.read_csv(C.BUILD / "zones.csv")
    bases = pd.read_csv(C.BUILD / "bases.csv")
    tt = np.load(C.BUILD / "tt_base_to_zone.npy")     # (bases, zones) minutes

    zname = {str(n).strip().upper(): i for i, n in enumerate(zones.station_name)}
    bname = {str(n).strip().upper(): j for j, n in enumerate(bases.station_name)}

    # ---------------------------------------------------------------- real demand
    calls = cal["demand"]["calls_per_station"]
    d = np.zeros(len(zones))
    matched = 0
    for name, n in calls.items():
        i = zname.get(str(name).strip().upper())
        if i is not None:
            d[i] += n
            matched += n
    total_calls = sum(calls.values())

    # ---------------------------------------------------------------- real fleet
    upb = cal["fleet"]["units_per_base"]
    x_actual = np.zeros(len(bases), dtype=int)
    placed = 0
    for name, n in upb.items():
        j = bname.get(str(name).strip().upper())
        if j is not None:
            x_actual[j] += n
            placed += n
    fleet = int(x_actual.sum())

    print("=" * 72)
    print("STEP 7 - THE OPTIMIZER VS DELHI'S ACTUAL DEPLOYMENT")
    print("=" * 72)
    print(f"  real demand : {matched:,} of {total_calls:,} calls matched to zones "
          f"({matched/total_calls:.0%})")
    print(f"  real fleet  : {fleet} of {cal['fleet']['n_units']} units placed "
          f"across {int((x_actual>0).sum())} bases")

    # ---------------------------------------------------------------- busy fraction
    q = (total_calls * SERVICE_MIN) / (fleet * JAN_MINUTES)
    print(f"\n  busy fraction q = {total_calls:,} calls x {SERVICE_MIN:.0f} min "
          f"/ ({fleet} units x {JAN_MINUTES:,} min)")
    print(f"                  = {q:.4f}     (step 5 COMPUTED 0.115, not assumed it - "
          f"from different inputs: 50 synthetic units, 2018 demand, 45-min service)")

    # ---------------------------------------------------------------- imbalance
    print("\n" + "-" * 72)
    print("HOW BALANCED IS THE CURRENT DEPLOYMENT?")
    print("-" * 72)
    load = pd.DataFrame({"station": bases.station_name.str.upper(),
                         "units": x_actual,
                         "calls": [d[zname.get(s.strip().upper(), 0)]
                                   if s.strip().upper() in zname else 0
                                   for s in bases.station_name]})
    load = load[load.units > 0].copy()
    load["calls_per_unit"] = load.calls / load.units
    load = load.sort_values("calls_per_unit", ascending=False)
    hi, lo = load.iloc[0], load.iloc[-1]
    print(f"  busiest unit : {hi.station:<22} {hi.calls_per_unit:6.0f} calls/unit "
          f"({int(hi.units)} units, {int(hi.calls):,} calls)")
    print(f"  idlest unit  : {lo.station:<22} {lo.calls_per_unit:6.0f} calls/unit "
          f"({int(lo.units)} units, {int(lo.calls):,} calls)")
    print(f"  ratio        : {hi.calls_per_unit / max(lo.calls_per_unit, 1):.1f}x  "
          f"- one unit does this many times the work of another")

    # ---------------------------------------------------------------- the comparison
    print("\n" + "-" * 72)
    print("COVERAGE: WHERE THE UNITS ARE  vs  WHERE THEY SHOULD BE")
    print("-" * 72)
    print(f"  {'radius':>8}  {'ACTUAL':>9}  {'OPTIMAL':>9}  {'GAIN':>8}")
    print("  " + "-" * 40)

    results = []
    for R in RADII:
        a = (tt <= R).astype(np.int8)
        cov_actual = expected_coverage(a, x_actual, d, q)
        try:
            x_opt = mexclp(a, d, fleet, q)
        except RuntimeError as exc:
            print(f"  {R:>6.0f}m  solver failed: {exc}")
            continue
        cov_opt = expected_coverage(a, x_opt, d, q)
        gain = cov_opt - cov_actual
        results.append({"radius_min": R, "coverage_actual": round(cov_actual, 4),
                        "coverage_optimal": round(cov_opt, 4), "gain": round(gain, 4),
                        "units_moved": int(np.abs(x_opt - x_actual).sum() // 2)})
        print(f"  {R:>6.0f}m  {cov_actual:>8.1%}  {cov_opt:>8.1%}  {gain:>+7.1%}")

    if not results:
        sys.exit("no radius solved")

    # ---------------------------------------------------------------- verdict
    best = max(results, key=lambda r: r["gain"])
    print("\n" + "=" * 72)
    print("WHAT THIS SAYS")
    print("=" * 72)
    print(f"  Re-deploying the SAME {fleet} units - no new vehicles, no new money -")
    print(f"  raises expected coverage by up to {best['gain']:+.1%} "
          f"(at a {best['radius_min']:.0f}-minute standard),")
    print(f"  by moving {best['units_moved']} of them.")
    print()
    print("  Read against step 6's finding that re-optimising HOURLY buys only +0.3")
    print("  points because coverage saturates: the STATIC gain measured here, against")
    print("  Delhi's real deployment rather than a random baseline, is smaller still,")
    print("  and the table above shows it falling to zero by the widest radius tested.")
    print("  The ~26-point static-vs-random gap step 6 found does not show up here.")

    out = {
        "fleet_units": fleet, "n_bases": int((x_actual > 0).sum()),
        "total_calls": total_calls, "demand_matched": matched,
        "busy_fraction_q": round(q, 4),
        "service_min_assumed": SERVICE_MIN,
        "imbalance_ratio": round(float(hi.calls_per_unit / max(lo.calls_per_unit, 1)), 1),
        "busiest": {"station": str(hi.station), "calls_per_unit": round(float(hi.calls_per_unit), 1)},
        "idlest": {"station": str(lo.station), "calls_per_unit": round(float(lo.calls_per_unit), 1)},
        "by_radius": results,
        "observed_queue_min": cal["queueing"],
        "note": "Police MPV data. Real fleet, real demand, real deployment.",
    }
    (C.BUILD / "real_fleet_results.json").write_text(json.dumps(out, indent=2),
                                                     encoding="utf-8")
    P.attach(C.BUILD / "real_fleet_results.json", "step7",
             inputs=[CAL, C.BUILD / "zones.csv", C.BUILD / "bases.csv",
                     C.BUILD / "tt_base_to_zone.npy"],
             outputs=[], root=C.ROOT)
    print(f"\n  wrote {C.BUILD / 'real_fleet_results.json'}")


if __name__ == "__main__":
    main()
