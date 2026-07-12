"""
Step 8 — model the system as it actually works, and validate against real waits.

Step 7 produced a contradiction worth taking seriously:

    MEXCLP says   : coverage 100%, reallocation gains nothing.
    The data says : one unit does 28x the work of another, and calls wait a
                    median of 4 minutes.

Both cannot be true. The resolution is that MEXCLP's central assumption is false here.
It treats the fleet as POOLABLE — any base within the radius may serve any zone — so a
Binda Pur call is deemed covered by any of the ~50 units within six minutes. But 74% of
real dispatches are same-station: units are bound to their beat. Binda Pur's calls are
answered by Binda Pur's two vehicles.

So the right model is not one big covering problem. It is 165 small QUEUES, one per
station, each with c_j servers. That is an Erlang-C system, and it predicts exactly the
thing MEXCLP cannot see: how long a call waits when every local unit is busy.

    python step8_queueing.py

The model is validated the only way that means anything — against the 109,945 real
observed waits. It was not fitted to them.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

import config as C

CAL = C.ROOT / "training-kit" / "build" / "calibration.json"

SERVICE_MIN = 30.0            # minutes a unit is tied up per call (stated assumption)
JAN_MINUTES = 31 * 24 * 60


def erlang_c(c: int, a: float) -> float:
    """Probability an arriving call finds every one of the c servers busy and must wait.

    `a` is the offered load in Erlangs (arrival rate x service time). If a >= c the
    station is overloaded — arrivals outpace service — and the queue grows without
    bound, so the wait is unbounded rather than merely long.
    """
    if c <= 0:
        return 1.0
    if a >= c:
        return 1.0
    terms = [a ** k / math.factorial(k) for k in range(c)]
    last = a ** c / math.factorial(c) * (c / (c - a))
    return last / (sum(terms) + last)


def mean_wait(c: int, a: float, service: float = SERVICE_MIN) -> float:
    """Erlang-C mean waiting time before a unit becomes free (minutes)."""
    if c <= 0 or a >= c:
        return float("inf")
    return erlang_c(c, a) * service / (c - a)


def system_wait(calls: np.ndarray, units: np.ndarray) -> tuple[float, np.ndarray]:
    """Demand-weighted mean wait across all stations, and the per-station waits."""
    loads = calls * SERVICE_MIN / JAN_MINUTES          # offered load in Erlangs
    waits = np.array([mean_wait(int(c), float(a)) for c, a in zip(units, loads)])
    finite = np.isfinite(waits)
    if not finite.any():
        return float("inf"), waits
    w = float((calls[finite] * waits[finite]).sum() / calls[finite].sum())
    return w, waits


def optimise_allocation(calls: np.ndarray, total_units: int, min_per_station: int = 1):
    """Place the units to minimise the demand-weighted wait — by marginal allocation.

    Give every staffed station one unit, then hand out each remaining unit to whichever
    station that unit helps most (largest drop in total waiting time). Because each
    station's wait is convex and decreasing in its own unit count, this greedy rule is
    optimal, and it needs no MILP solver.
    """
    n = len(calls)
    active = calls > 0
    units = np.where(active, min_per_station, 0).astype(int)

    remaining = total_units - int(units.sum())
    if remaining < 0:
        sys.exit("fewer units than staffed stations — cannot allocate")

    loads = calls * SERVICE_MIN / JAN_MINUTES

    def station_cost(j: int, c: int) -> float:
        w = mean_wait(c, float(loads[j]))
        return calls[j] * (w if math.isfinite(w) else 1e9)

    # current marginal benefit of one more unit at each station
    gain = np.zeros(n)
    for j in range(n):
        if active[j]:
            gain[j] = station_cost(j, units[j]) - station_cost(j, units[j] + 1)

    for _ in range(remaining):
        j = int(np.argmax(gain))
        units[j] += 1
        gain[j] = station_cost(j, units[j]) - station_cost(j, units[j] + 1)

    return units


def main() -> None:
    if not CAL.exists():
        sys.exit(f"Run training-kit/calibrate.py first — {CAL} not found.")
    cal = json.loads(CAL.read_text(encoding="utf-8"))

    upb = cal["fleet"]["units_per_base"]
    cps = cal["demand"]["calls_per_station"]
    obs = cal["queueing"]

    stations = sorted(set(upb) | set(cps))
    calls = np.array([float(cps.get(s, 0)) for s in stations])
    units = np.array([int(upb.get(s, 0)) for s in stations])

    # A station with calls but no unit of its own is served from elsewhere; it has no
    # local queue, so it cannot be modelled here. Report it rather than silently dropping.
    orphan = (calls > 0) & (units == 0)
    if orphan.any():
        print(f"note: {int(orphan.sum())} stations have demand but no home unit "
              f"({int(calls[orphan].sum()):,} calls) — excluded from the queue model.\n")
    keep = (calls > 0) & (units > 0)
    stations = [s for s, k in zip(stations, keep) if k]
    calls, units = calls[keep], units[keep]
    fleet = int(units.sum())

    print("=" * 72)
    print("STEP 8 — THE FLEET AS 165 QUEUES, NOT ONE POOL")
    print("=" * 72)
    print(f"  {len(stations)} stations · {fleet} units · {int(calls.sum()):,} calls")
    print(f"  assumption: a unit is busy {SERVICE_MIN:.0f} min per call\n")

    # ---------------------------------------------------------------- validation
    w_actual, waits = system_wait(calls, units)
    print("-" * 72)
    print("DOES THE MODEL MATCH REALITY?  (it was NOT fitted to these numbers)")
    print("-" * 72)
    print(f"  {'':<24}{'MODEL':>10}{'OBSERVED':>12}")
    print(f"  {'mean wait for a unit':<24}{w_actual:>9.2f}m{obs['mean_min']:>11.2f}m")
    print(f"  {'':<24}{'':>10}{'  (n=' + format(obs['n_rows'], ',') + ')':>12}")
    err = abs(w_actual - obs["mean_min"]) / obs["mean_min"] if obs["mean_min"] else 0
    if err < 0.35:
        print(f"\n  Within {err:.0%} of the observed mean, from an independent model with")
        print(f"  ONE assumption ({SERVICE_MIN:.0f}-min service time). The station-queue")
        print(f"  picture is the right one — MEXCLP's pooled fleet is not.")
    else:
        print(f"\n  Off by {err:.0%}. Either the {SERVICE_MIN:.0f}-min service time is wrong,")
        print(f"  or units are not as station-bound as the 74% same-station rate implies.")

    # ---------------------------------------------------------------- overload
    loads = calls * SERVICE_MIN / JAN_MINUTES
    rho = loads / units
    over = rho >= 1.0
    print("\n" + "-" * 72)
    print("WHERE THE SYSTEM IS BREAKING")
    print("-" * 72)
    if over.any():
        print(f"  {int(over.sum())} stations are OVERLOADED (arrivals outpace service —")
        print(f"  the queue never clears):")
        for j in np.argsort(-rho)[:int(over.sum())][:8]:
            print(f"    {stations[j]:<24} {int(units[j])} units · "
                  f"{int(calls[j]):,} calls · utilisation {rho[j]:.0%}")
    else:
        print("  No station is formally overloaded, but utilisation is far from even:")
    busiest = np.argsort(-rho)[:5]
    idlest = np.argsort(rho)[:5]
    print(f"\n  {'MOST STRETCHED':<26}{'util':>6}{'wait':>9}")
    for j in busiest:
        w = waits[j]
        print(f"    {stations[j]:<24}{rho[j]:>5.0%}{(f'{w:.1f}m' if np.isfinite(w) else 'inf'):>9}")
    print(f"\n  {'MOST IDLE':<26}{'util':>6}{'wait':>9}")
    for j in idlest:
        print(f"    {stations[j]:<24}{rho[j]:>5.0%}{waits[j]:>8.1f}m")

    # ---------------------------------------------------------------- reallocation
    print("\n" + "-" * 72)
    print("REALLOCATE THE SAME FLEET — NO NEW VEHICLES")
    print("-" * 72)
    opt = optimise_allocation(calls, fleet)
    w_opt, waits_opt = system_wait(calls, opt)
    moved = int(np.abs(opt - units).sum() // 2)

    print(f"  {'':<22}{'NOW':>10}{'OPTIMAL':>10}")
    print(f"  {'mean wait':<22}{w_actual:>9.2f}m{w_opt:>9.2f}m")
    print(f"  {'overloaded stations':<22}{int(over.sum()):>10}"
          f"{int((loads / np.maximum(opt, 1) >= 1.0).sum()):>10}")
    print(f"  {'worst utilisation':<22}{rho.max():>9.0%}"
          f"{(loads / np.maximum(opt, 1)).max():>9.0%}")
    print(f"\n  {moved} of {fleet} units move ({moved/fleet:.0%} of the fleet).")
    if np.isfinite(w_actual) and np.isfinite(w_opt) and w_actual > 0:
        print(f"  Mean wait falls {w_actual:.2f} -> {w_opt:.2f} min "
              f"({(1 - w_opt/w_actual):.0%} reduction), at zero cost.")

    gainers = np.argsort(-(opt - units))[:6]
    losers = np.argsort(opt - units)[:6]
    print(f"\n  {'REINFORCE':<26}{'now':>5}{'->':>4}{'opt':>5}")
    for j in gainers:
        if opt[j] > units[j]:
            print(f"    {stations[j]:<24}{int(units[j]):>5}{'->':>4}{int(opt[j]):>5}")
    print(f"\n  {'DRAW DOWN':<26}{'now':>5}{'->':>4}{'opt':>5}")
    for j in losers:
        if opt[j] < units[j]:
            print(f"    {stations[j]:<24}{int(units[j]):>5}{'->':>4}{int(opt[j]):>5}")

    # ---------------------------------------------------------------- save
    out = {
        "model": "Erlang-C per station (station-bound fleet)",
        "service_min_assumed": SERVICE_MIN,
        "n_stations": len(stations), "fleet": fleet,
        "validation": {
            "model_mean_wait_min": round(w_actual, 2),
            "observed_mean_wait_min": obs["mean_min"],
            "observed_median_wait_min": obs["median_min"],
            "observed_n": obs["n_rows"],
            "relative_error": round(err, 3),
        },
        "current": {"overloaded_stations": int(over.sum()),
                    "max_utilisation": round(float(rho.max()), 3),
                    "mean_wait_min": round(w_actual, 2)},
        "optimised": {"mean_wait_min": round(w_opt, 2),
                      "units_moved": moved,
                      "max_utilisation": round(float((loads / np.maximum(opt, 1)).max()), 3)},
        "allocation": {s: {"calls": int(c), "now": int(u), "optimal": int(o)}
                       for s, c, u, o in zip(stations, calls, units, opt)},
    }
    (C.BUILD / "queueing_results.json").write_text(json.dumps(out, indent=2),
                                                   encoding="utf-8")
    print(f"\n  wrote {C.BUILD / 'queueing_results.json'}")


if __name__ == "__main__":
    main()
