"""
Step 5 - The optimizer.

Three models, in the order a thesis should present them.

1. STATIC MEXCLP  (Daskin 1983)
   Park p ambulances across candidate bases, once, to maximise EXPECTED coverage.
   Expected, not guaranteed, because an ambulance may be busy: with a system busy
   fraction q, a zone covered by k ambulances is reachable with probability
   1 - q^k. So the objective is

       max  sum_i  d_i * sum_{k=1..K} (1-q) * q^(k-1) * y_ik

   where y_ik = 1 if zone i is covered by at least k ambulances. This is the
   standard linearisation of the concave 1 - q^k.

   The one modification: coverage uses the per-zone budget T_i from step 4, so
   a_ij = 1 iff travel(base j -> zone i) <= T_i. That is what makes this
   HOSPITAL-AWARE - the scene-to-hospital leg is already inside T_i.

2. HOURLY MEXCLP
   Re-solve independently for each hour's demand. This is the upper bound on what
   relocation could achieve - it ignores the cost of actually moving the vehicles.

3. MULTI-PERIOD RELOCATION  (Schmid & Doerner 2010, mDSM structure)
   Chain the 24 hourly configurations with relocation flow variables and pay for
   every move:

       max  sum_t [expected coverage in t]  -  beta * sum_t sum_{j,j'} r_jj't
       s.t. x_jt + inflow - outflow = x_j,t+1        (flow conservation)

   Sweeping beta traces the COVERAGE vs NUMBER-OF-RELOCATIONS frontier. That
   frontier is the answer to "minimal reallocation, maximum coverage" - it shows
   how much coverage a control room gives up by refusing to move crews around.

Run:  python coverage-optimizer/step5_optimize.py
      python coverage-optimizer/step5_optimize.py --fleet 200 --periods 24
"""
import argparse
import gc
import json
import time

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pulp

import config as C
import provenance as P

# Coverage beyond this many ambulances adds almost nothing: with q=0.3 the 6th
# ambulance contributes (1-q)q^5 = 0.0017 of a zone's weight. Capping K keeps the
# model small without materially changing the optimum.
K_MAX = 6


class SolveFailed(RuntimeError):
    """Raised when the solver did not prove optimality.

    Reporting coverage read off a model that never converged is how fabricated
    numbers get into a thesis. Fail loudly instead.
    """


def pick_solver(time_limit=120, prefer="cbc"):
    """Choose a MILP solver.

    CBC is the default despite being slower, because it runs as a SEPARATE PROCESS and
    hands its memory back after every solve. HiGHS (the `highspy` binding) solves
    in-process, so across the dozens of solves in the fleet sweep its native buffers
    accumulate; on a memory-tight machine the later multi-period solve is then killed by
    the OS with no traceback at all. Pass --solver highs on a machine with headroom.

    Note PuLP exposes HiGHS as `HiGHS`, not `HiGHS_CMD` (a standalone binary that is
    usually absent - probing for it silently falls back to CBC).
    """
    order = (
        ((pulp.HiGHS, "HiGHS"), (pulp.PULP_CBC_CMD, "CBC"))
        if prefer == "highs"
        else ((pulp.PULP_CBC_CMD, "CBC"), (pulp.HiGHS, "HiGHS"))
    )
    for factory, name in order:
        try:
            solver = factory(msg=False, timeLimit=time_limit)
            if solver.available():
                return solver, name
        except Exception:  # noqa: BLE001 - solver not installed; try the next
            continue
    raise SolveFailed("no MILP solver available (install highspy or CBC)")


def estimate_busy_fraction(zones, fleet, service_time_min=45.0):
    """q = fraction of time a given ambulance is busy.

    Total workload = calls/hour * mean service time (travel + on-scene + transport +
    handover + return). Divided across the fleet, that is each vehicle's utilisation.
    """
    calls_per_hour = zones["calls_per_hour"].sum()
    busy_vehicle_hours = calls_per_hour * (service_time_min / 60.0)
    return float(np.clip(busy_vehicle_hours / fleet, 0.01, 0.95))


def coverage_matrix(tt_base_zone, budgets):
    """a[j, i] = 1 iff an ambulance at base j reaches zone i within that zone's budget."""
    return (tt_base_zone <= budgets[None, :]).astype(np.int8)


def expected_coverage(a, x, demand, q):
    """Evaluate expected coverage of a given allocation x (no solver involved)."""
    k = a.T @ x                       # ambulances covering each zone
    return float(np.sum(demand * (1.0 - q ** k)))


def solve_mexclp(a, demand, fleet, q, solver, cap_per_base=4):
    """Static MEXCLP. Returns the allocation x (ambulances per base)."""
    n_bases, n_zones = a.shape
    model = pulp.LpProblem("MEXCLP", pulp.LpMaximize)

    x = pulp.LpVariable.dicts("x", range(n_bases), lowBound=0, upBound=cap_per_base,
                              cat="Integer")
    y = pulp.LpVariable.dicts("y", (range(n_zones), range(1, K_MAX + 1)), cat="Binary")

    model += pulp.lpSum(
        demand[i] * (1 - q) * (q ** (k - 1)) * y[i][k]
        for i in range(n_zones)
        for k in range(1, K_MAX + 1)
    )

    for i in range(n_zones):
        reachable = np.nonzero(a[:, i])[0]
        model += (
            pulp.lpSum(x[j] for j in reachable)
            >= pulp.lpSum(y[i][k] for k in range(1, K_MAX + 1))
        )
        # Break symmetry: cannot be covered k+1 times without being covered k times.
        for k in range(1, K_MAX):
            model += y[i][k] >= y[i][k + 1]

    model += pulp.lpSum(x[j] for j in range(n_bases)) == fleet

    model.solve(solver)
    status = pulp.LpStatus[model.status]
    if status != "Optimal":
        raise SolveFailed(f"static MEXCLP did not solve to optimality (status={status})")

    allocation = np.array([int(round(x[j].value() or 0)) for j in range(n_bases)])

    # The fleet sweep runs dozens of these. PuLP model objects and the solver's native
    # buffers accumulate, and on an 8 GB machine the later multi-period solve then gets
    # killed with no traceback. Drop the model explicitly.
    del model, x, y
    gc.collect()

    return allocation


def solve_multiperiod(a, demand_t, fleet, q_t, beta, solver, neighbours,
                      cap_per_base=4, time_limit=300, k_max=4):
    """Multi-period relocation with a per-move penalty beta.

    Two reductions keep this solvable on a laptop. Both are principled, not arbitrary:

    * Relocation is restricted to each base's nearest `neighbours` bases. Moving a crew
      across the whole city is never worth it, so the excluded flows would be zero anyway.
    * Coverage levels are capped at `k_max`. With q around 0.1, the 5th ambulance to
      cover a zone adds (1-q)q^4 = 0.0001 of its weight - below the noise floor.

    The full model (174 bases x 24 periods x 8 neighbours) is ~33k integer flow variables
    plus ~25k binaries and exhausts memory on an 8 GB machine. The caller is expected to
    pass a reduced base set.
    """
    n_bases, n_zones = a.shape
    n_periods = len(demand_t)

    model = pulp.LpProblem("MultiPeriodRelocation", pulp.LpMaximize)

    x = pulp.LpVariable.dicts(
        "x", (range(n_bases), range(n_periods)), lowBound=0, upBound=cap_per_base,
        cat="Integer",
    )
    y = pulp.LpVariable.dicts(
        "y", (range(n_zones), range(1, k_max + 1), range(n_periods)), cat="Binary"
    )
    # r[(j, j2, t)] = vehicles moved from j to j2 between period t and t+1.
    moves = [(j, j2, t)
             for j in range(n_bases)
             for j2 in neighbours[j]
             for t in range(n_periods)]
    r = pulp.LpVariable.dicts("r", moves, lowBound=0, cat="Integer")

    # The busy fraction varies by period: at the 21:00 peak far more of the fleet is
    # already committed than at 04:00, so a zone needs MORE overlapping ambulances to
    # stay reachable. Holding q constant across the day erases exactly the effect that
    # makes relocation worth doing.
    coverage_terms = pulp.lpSum(
        demand_t[t][i] * (1 - q_t[t]) * (q_t[t] ** (k - 1)) * y[i][k][t]
        for t in range(n_periods)
        for i in range(n_zones)
        for k in range(1, k_max + 1)
    )
    relocation_terms = pulp.lpSum(r[m] for m in moves)
    model += coverage_terms - beta * relocation_terms

    for t in range(n_periods):
        for i in range(n_zones):
            reachable = np.nonzero(a[:, i])[0]
            if reachable.size == 0:
                continue
            model += (
                pulp.lpSum(x[j][t] for j in reachable)
                >= pulp.lpSum(y[i][k][t] for k in range(1, k_max + 1))
            )
            for k in range(1, k_max):
                model += y[i][k][t] >= y[i][k + 1][t]
        model += pulp.lpSum(x[j][t] for j in range(n_bases)) == fleet

    # Flow conservation, wrapping around so the day is a cycle (the fleet ends where
    # it started, which is what makes the schedule repeatable day after day).
    for t in range(n_periods):
        nxt = (t + 1) % n_periods
        for j in range(n_bases):
            outflow = pulp.lpSum(r[(j, j2, t)] for j2 in neighbours[j])
            inflow = pulp.lpSum(
                r[(j2, j, t)] for j2 in range(n_bases) if j in neighbours[j2]
            )
            model += x[j][t] - outflow + inflow == x[j][nxt]
        # Cannot move out more vehicles than are parked there.
        for j in range(n_bases):
            model += pulp.lpSum(r[(j, j2, t)] for j2 in neighbours[j]) <= x[j][t]

    model.solve(solver)
    status = pulp.LpStatus[model.status]
    if status not in ("Optimal",):
        # A time-limited MILP can still carry a usable incumbent, but PuLP does not
        # distinguish "hit the limit with a good solution" from "found nothing". Refuse
        # to report either as a result.
        raise SolveFailed(
            f"multi-period relocation did not solve to optimality (status={status}). "
            f"Raise --time-limit, cut --periods, or reduce --neighbours."
        )

    alloc = np.array(
        [[int(round(x[j][t].value() or 0)) for t in range(n_periods)]
         for j in range(n_bases)]
    )
    n_moves = int(round(sum((r[m].value() or 0) for m in moves)))

    del model, x, y, r
    gc.collect()

    return alloc, n_moves, status


def build_scenario(zones, hospitals, tt_base_zone, tt_zone_hosp, emergency_only):
    """Assemble the coverage matrix and demand weights for one hospital scenario."""
    if emergency_only:
        mask = hospitals["has_emergency_tag"].values.astype(bool)
        label = f"emergency-capable only ({int(mask.sum())} hospitals)"
    else:
        mask = np.ones(len(hospitals), dtype=bool)
        label = f"all OSM hospitals ({int(mask.sum())})"

    hospital_time = tt_zone_hosp[:, mask].min(axis=1)
    budgets = C.TOTAL_BUDGET_MIN - C.ON_SCENE_MIN - hospital_time

    demand = zones["demand_weight"].values.copy()
    attainable = budgets > 0

    # Zones with T_i <= 0 can never be covered by ANY allocation. Zeroing their demand
    # keeps them out of the objective; their weight is still counted in the denominator
    # when coverage is reported against total city demand, which is the honest number.
    a = coverage_matrix(tt_base_zone, budgets)
    a[:, ~attainable] = 0
    demand_eff = demand.copy()
    demand_eff[~attainable] = 0.0

    return {
        "label": label,
        "a": a,
        "demand_total": demand,
        "demand_eff": demand_eff,
        "attainable": attainable,
        "attainable_share": float(demand[attainable].sum()),
        "budgets": budgets,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--periods", type=int, default=6, choices=[4, 6, 8, 12, 24],
                        help="relocation periods per day (6 = four-hour shift blocks)")
    parser.add_argument("--neighbours", type=int, default=6,
                        help="relocation is allowed only to this many nearest bases")
    parser.add_argument("--time-limit", type=int, default=600)
    parser.add_argument("--solver", choices=["cbc", "highs"], default="cbc",
                        help="cbc is memory-safe (subprocess); highs is faster but "
                             "accumulates memory in-process")
    parser.add_argument("--fleet-grid", type=int, nargs="+",
                        default=[5, 10, 15, 20, 25, 30, 40, 50, 70, 100])
    args = parser.parse_args()

    print("Step 5 - the coverage optimizer\n")

    zones = pd.read_csv(C.BUILD / "zones.csv")
    hospitals = pd.read_csv(C.BUILD / "hospitals.csv")
    hourly = pd.read_csv(C.BUILD / "demand_hourly.csv")
    tt_base_zone = np.load(C.BUILD / "tt_base_to_zone.npy")
    tt_zone_hosp = np.load(C.BUILD / "tt_zone_to_hospital.npy")

    solver, solver_name = pick_solver(args.time_limit, args.solver)
    print(f"  solver : {solver_name}")
    print(f"  demand : {int(zones['calls_2018'].sum()):,} accident calls in 2018 "
          f"({zones['calls_per_hour'].sum():.1f}/hour city-wide)\n")

    scenarios = [
        build_scenario(zones, hospitals, tt_base_zone, tt_zone_hosp, False),
        build_scenario(zones, hospitals, tt_base_zone, tt_zone_hosp, True),
    ]

    results = {"solver": solver_name, "scenarios": []}

    # ------------------------------------------------------------------------
    # HOW MANY AMBULANCES DOES DELHI NEED?
    #
    # This is the question the data can actually answer. A fixed fleet of 150 makes
    # the problem degenerate: at 7.65 calls/hour the busy fraction is 0.04, every
    # zone is trivially covered, and there is nothing left to optimise. Sweeping the
    # fleet size instead produces the curve that matters - and note q is recomputed at
    # each size, so a small fleet is correctly penalised for being busy.
    # ------------------------------------------------------------------------
    print("=" * 74)
    print("  FLEET SIZE SWEEP - how many ambulances are needed for the 30-min chain?")
    print("=" * 74)

    for sc in scenarios:
        a, demand_eff = sc["a"], sc["demand_eff"]
        ceiling = sc["attainable_share"]

        print(f"\n  {sc['label']}")
        print(f"  feasible ceiling: {100 * ceiling:.1f}% of city demand "
              f"({int((~sc['attainable']).sum())} zones unreachable at any fleet size)")
        print(f"\n  {'fleet':>6} {'q':>7} {'bases':>6} {'% of city':>10} {'% of feasible':>14}")

        curve = []
        for fleet in args.fleet_grid:
            q = estimate_busy_fraction(zones, fleet)
            x = solve_mexclp(a, demand_eff, fleet, q, solver)
            cov_city = expected_coverage(a, x, demand_eff, q)      # of TOTAL city demand
            cov_feasible = cov_city / ceiling if ceiling > 0 else 0.0
            curve.append({"fleet": fleet, "q": q, "bases_used": int((x > 0).sum()),
                          "coverage_of_city": cov_city,
                          "coverage_of_feasible": cov_feasible})
            print(f"  {fleet:>6d} {q:>7.3f} {int((x > 0).sum()):>6d} "
                  f"{100 * cov_city:>9.1f}% {100 * cov_feasible:>13.1f}%")

        # Smallest fleet meeting the 95% target, measured against total city demand.
        hit = [c for c in curve if c["coverage_of_city"] >= C.COVERAGE_TARGET]
        if hit:
            need = hit[0]["fleet"]
            print(f"\n  --> {need} ambulances reach the 95% target.")
        else:
            best = max(curve, key=lambda c: c["coverage_of_city"])
            print(f"\n  --> the 95% target is UNREACHABLE in this scenario.")
            print(f"      Ceiling is {100 * ceiling:.1f}% of city demand; the best any")
            print(f"      fleet achieves is {100 * best['coverage_of_city']:.1f}% "
                  f"(at {best['fleet']} vehicles).")
            need = None

        sc["curve"] = curve
        sc["fleet_for_target"] = need
        results["scenarios"].append({
            "label": sc["label"],
            "feasible_ceiling": ceiling,
            "fleet_for_95pct": need,
            "curve": curve,
        })

    # ------------------------------------------------------------------------
    # THE DEMO'S DEPLOYMENT.
    #
    # This answers a different question from the RELOCATION section below. Relocation
    # deliberately solves at a constrained fleet (see the comment above `tight = [...]`)
    # so there is scarcity left for relocation to relieve - that fleet has no meaning as
    # a deployment. The live demo (call-agent/frontend/fleet_dispatcher.py) needs an
    # actual deployment to dispatch ambulances from, so it is solved separately here, at
    # the fleet size this project publishes as reaching the 95% target in the
    # all-hospitals scenario. q depends on fleet size, so it is recomputed for this
    # fleet rather than reused from the sweep above.
    # ------------------------------------------------------------------------
    demo_scenario = scenarios[0]   # all-hospitals: the scenario the published target refers to
    demo_fleet = demo_scenario["fleet_for_target"]
    if demo_fleet is not None:
        demo_reason = f"{demo_fleet} ambulances reach the 95% target (published deployment)"
    else:
        demo_fleet = demo_scenario["curve"][-1]["fleet"]
        demo_reason = (f"95% target unreached in this scenario; falling back to the "
                        f"largest swept fleet ({demo_fleet})")
    demo_q = estimate_busy_fraction(zones, demo_fleet)
    demo_x = solve_mexclp(demo_scenario["a"], demo_scenario["demand_eff"], demo_fleet,
                          demo_q, solver)
    np.save(C.BUILD / "alloc_static.npy", demo_x)
    print(f"\n  demo allocation -> build/alloc_static.npy "
          f"({int(demo_x.sum())} units, fleet={demo_fleet}): {demo_reason}")

    # ------------------------------------------------------------------------
    # RELOCATION, at a fleet size where the problem is actually tight.
    #
    # Relocation can only help where coverage is scarce. Pick the smallest fleet in the
    # sweep that is genuinely constrained (below the target) so there is headroom to win.
    # ------------------------------------------------------------------------
    sc = scenarios[0]   # the all-hospitals scenario: a real optimum exists there
    tight = [c for c in sc["curve"] if c["coverage_of_city"] < C.COVERAGE_TARGET]
    fleet = tight[-1]["fleet"] if tight else sc["curve"][0]["fleet"]
    q = estimate_busy_fraction(zones, fleet)
    a, demand_eff = sc["a"], sc["demand_eff"]

    print("\n" + "=" * 74)
    print(f"  RELOCATION - at a constrained fleet of {fleet} (q = {q:.3f})")
    print("=" * 74)
    print("  (relocation only pays where coverage is scarce; at a large fleet every")
    print("   zone is already covered and there is nothing to win)\n")

    # Demand aggregated into shift blocks. Moving crews every single hour is not something
    # a real control room would accept, and a 24-period MILP over 174 bases exhausts memory
    # on a laptop. Blocks of 24/periods hours are both realistic and tractable.
    n_periods = args.periods
    block = 24 // n_periods

    # Two things vary across the day and BOTH matter:
    #   * WHERE the calls are        -> demand_t (a distribution, sums to 1)
    #   * HOW MANY calls there are   -> volume_t, which drives the busy fraction q_t
    # Delhi's call volume swings 5.25x between 04:00 and 21:00. At the peak far more of
    # the fleet is already committed, so coverage gets scarce exactly when demand is
    # highest - and that is the whole reason relocation pays. Holding q fixed across the
    # day (as a naive implementation does) erases the effect being measured.
    demand_t, volume_t, q_t = [], [], []
    for t in range(n_periods):
        hours_in_block = range(t * block, (t + 1) * block)
        slot = (
            hourly[hourly["hour"].isin(hours_in_block)]
            .groupby("zone_id")["rate_per_hour"].mean()
        )
        d = zones["zone_id"].map(slot).fillna(0.0).values
        d[~sc["attainable"]] = 0.0
        calls_per_hour = float(d.sum())
        volume_t.append(calls_per_hour)
        demand_t.append(d / calls_per_hour if calls_per_hour > 0 else d)
        busy = calls_per_hour * (45.0 / 60.0) / fleet
        q_t.append(float(np.clip(busy, 0.01, 0.95)))

    # Coverage over the day must be weighted by how many calls each block carries -
    # a quiet 04:00 block should not count the same as the 21:00 peak.
    w = np.array(volume_t) / sum(volume_t)

    print(f"  demand aggregated into {n_periods} blocks of {block}h")
    print(f"  call rate varies {min(volume_t):.1f} to {max(volume_t):.1f} per hour "
          f"({max(volume_t) / min(volume_t):.1f}x), so q varies "
          f"{min(q_t):.3f} to {max(q_t):.3f}\n")

    x_static = solve_mexclp(a, demand_eff, fleet, q, solver)
    static_by_period = [expected_coverage(a, x_static, demand_t[t], q_t[t])
                        for t in range(n_periods)]

    period_cov, period_alloc = [], []
    for t in range(n_periods):
        x_t = solve_mexclp(a, demand_t[t], fleet, q_t[t], solver)
        period_alloc.append(x_t)
        period_cov.append(expected_coverage(a, x_t, demand_t[t], q_t[t]))

    mean_static = float(np.dot(w, static_by_period))
    mean_period = float(np.dot(w, period_cov))
    print(f"  static plan, call-weighted over the day : {100 * mean_static:.2f}%")
    print(f"  perfect per-block re-optimisation       : {100 * mean_period:.2f}%")
    print(f"  HEADROOM available to relocation        : "
          f"+{100 * (mean_period - mean_static):.2f} points\n")

    # Restrict the multi-period model to bases the optimizer actually uses. A base left
    # empty in the static plan AND in every per-block optimum is never a sensible place to
    # relocate to, so dropping it costs nothing and shrinks the MILP by an order of magnitude.
    used = (x_static > 0)
    for x_t in period_alloc:
        used |= (x_t > 0)
    keep = np.nonzero(used)[0]
    a_r = a[keep, :]
    tt_r = tt_base_zone[np.ix_(keep, keep)]

    order = np.argsort(tt_r, axis=1)
    neighbours = {j: [int(k) for k in order[j, 1:args.neighbours + 1]]
                  for j in range(len(keep))}

    n_flow = len(keep) * args.neighbours * n_periods
    n_bin = a.shape[1] * 4 * n_periods
    print(f"  relocation model: {len(keep)} of {a.shape[0]} bases kept "
          f"(the ones actually used)")
    print(f"                   ~{n_flow:,} flow vars, ~{n_bin:,} binaries\n")

    print(f"  --- coverage vs relocations frontier (beta sweep) ---")
    print(f"  {'beta':>8}  {'coverage':>9}  {'moves/day':>10}  {'solve':>7}")

    frontier = []
    for beta in [0.0, 0.001, 0.005, 0.02, 0.10]:
        t0 = time.time()
        # A fresh solver per point: the sweep above left native buffers behind, and a
        # reused solver object is what pushed the earlier runs into an OOM kill.
        mp_solver, _ = pick_solver(args.time_limit, args.solver)
        try:
            alloc, n_moves, status = solve_multiperiod(
                a_r, demand_t, fleet, q_t, beta, mp_solver, neighbours,
                time_limit=args.time_limit,
            )
        except SolveFailed as exc:
            print(f"  {beta:>8.4f}  {'--':>9}  {'--':>10}  FAILED: {exc}")
            continue
        cov = float(np.dot(w, [
            expected_coverage(a_r, alloc[:, t], demand_t[t], q_t[t])
            for t in range(n_periods)
        ]))
        frontier.append({"beta": beta, "coverage": cov, "moves": n_moves})
        print(f"  {beta:>8.4f}  {100 * cov:>8.2f}%  {n_moves:>10d}  {time.time() - t0:>6.0f}s")

    results["relocation"] = {
        "fleet": fleet, "periods": n_periods,
        "busy_fraction_by_period": q_t,
        "call_rate_by_period": volume_t,
        "coverage_static": mean_static, "coverage_periodic_ideal": mean_period,
        "headroom_points": 100 * (mean_period - mean_static),
        "frontier": frontier,
    }
    (C.BUILD / "optimizer_results.json").write_text(
        json.dumps(results, indent=2, default=float)
    )
    P.attach(C.BUILD / "optimizer_results.json", "step5",
             inputs=[C.BUILD / "zones.csv", C.BUILD / "hospitals.csv",
                     C.BUILD / "demand_hourly.csv",
                     C.BUILD / "tt_base_to_zone.npy",
                     C.BUILD / "tt_zone_to_hospital.npy"],
             outputs=[C.BUILD / "alloc_static.npy"], root=C.ROOT)

    # ---------------------------------------------------------------- charts
    fig, axes = plt.subplots(1, 3, figsize=(16.5, 4.8))

    ax = axes[0]
    for sc_i, colour in zip(scenarios, ["#2f855a", "#c53030"]):
        fleets = [c["fleet"] for c in sc_i["curve"]]
        cov = [100 * c["coverage_of_city"] for c in sc_i["curve"]]
        ax.plot(fleets, cov, "o-", color=colour, lw=2, label=sc_i["label"])
        ax.axhline(100 * sc_i["attainable_share"], color=colour, ls=":", alpha=0.6)
    ax.axhline(100 * C.COVERAGE_TARGET, color="#1a202c", ls="--", lw=1.5,
               label="95% target")
    ax.set_xlabel("fleet size (ambulances)")
    ax.set_ylabel("expected coverage (% of all city demand)")
    ax.set_title("How many ambulances does Delhi need?\n(dotted = feasible ceiling)")
    ax.legend(fontsize=7.5, loc="lower right")
    ax.grid(alpha=0.3)
    ax.set_ylim(0, 105)

    ax = axes[1]
    blocks = [t * block for t in range(n_periods)]
    ax.plot(blocks, [100 * c for c in static_by_period], "o-", color="#2b6cb0",
            label="static plan")
    ax.plot(blocks, [100 * c for c in period_cov], "s-", color="#2f855a",
            label="re-optimised each block")
    ax.fill_between(blocks, [100 * c for c in static_by_period],
                    [100 * c for c in period_cov], alpha=0.2, color="#2f855a")
    ax.set_xlabel(f"hour of day (start of each {block}h block)")
    ax.set_ylabel("expected coverage (%)")
    ax.set_title(f"What relocation can win (fleet = {fleet})\nshaded = the headroom")
    ax.legend(fontsize=8)
    ax.grid(alpha=0.3)

    ax = axes[2]
    if frontier:
        moves = [f["moves"] for f in frontier]
        covs = [100 * f["coverage"] for f in frontier]
        ax.plot(moves, covs, "o-", color="#c53030", lw=2)
        for f in frontier:
            ax.annotate(f"beta={f['beta']:g}", (f["moves"], 100 * f["coverage"]),
                        textcoords="offset points", xytext=(6, -10), fontsize=7)
        ax.set_xlabel("ambulance relocations per day")
        ax.set_ylabel("expected coverage (%)")
    else:
        ax.text(0.5, 0.5, "no frontier point solved\nto optimality",
                ha="center", va="center", transform=ax.transAxes)
    ax.set_title("Minimal relocation vs maximum coverage\n(the choice a control room faces)")
    ax.grid(alpha=0.3)

    fig.tight_layout()
    fig.savefig(C.FIGURES / "optimizer.png", dpi=140)
    plt.close(fig)
    print(f"\n  charts -> figures/optimizer.png")
    print("\nDone.")


if __name__ == "__main__":
    main()
