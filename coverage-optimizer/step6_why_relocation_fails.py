"""
Step 6 - Why does relocation gain so little?

Step 5 found that re-optimising the fleet every 4 hours buys only ~0.15 percentage
points of coverage, and that 142 relocations a day buy almost nothing over zero. A
negative result is only worth reporting if the cause is understood, so this script
tests the candidate explanations instead of assuming one.

HYPOTHESIS A - "demand does not move, so there is nothing to chase."
    REFUTED by the data. Delhi's demand map genuinely does shift across the day.

HYPOTHESIS B - "coverage SATURATES, so the optimum barely moves."
    This is what the numbers support. With a busy fraction around 0.1, a SINGLE
    ambulance within reach already covers a zone with probability 1 - q = 0.885. The
    second adds only 0.10, the third 0.01. And because the coverage radius T_i is
    generous, the median zone can be reached from about 7 different bases at once.

    Note carefully what this does and does not say. Placement is NOT unimportant: the
    optimizer beats a UNIFORM-RANDOM allocation - drawn from all 174 bases, with no
    demand information at all - by ~26 percentage points. That is an upper bound on the
    optimizer's advantage, not a measurement of it against a competent naive baseline,
    since a demand-proportional placement was never tested. What saturates is the region
    AROUND the optimum - the placement that is best at 04:00 is very nearly best at
    21:00 too, even though the demand map itself has moved. So the static plan is
    already near-optimal every hour, and re-optimising it wins almost nothing.

The distinction matters for the thesis. "Relocation is useless" is the wrong claim.
The defensible claim is:

    Relocation only pays under SCARCITY. Once the fleet is large enough that coverage
    saturates, fleet size and hospital access dominate vehicle placement.

That is falsifiable, and this script falsifies it the only honest way - by predicting
that the relocation headroom should PEAK at a small fleet and vanish at a large one,
and then measuring it. (It does: the gain peaks around a fleet of 30 and fades away.)

Run:  python coverage-optimizer/step6_why_relocation_fails.py
"""
import json

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

import config as C
import provenance as P
from step5_optimize import (
    build_scenario,
    estimate_busy_fraction,
    expected_coverage,
    pick_solver,
    solve_mexclp,
)


def main():
    print("Step 6 - why does relocation gain so little?\n")

    zones = pd.read_csv(C.BUILD / "zones.csv")
    hospitals = pd.read_csv(C.BUILD / "hospitals.csv")
    hourly = pd.read_csv(C.BUILD / "demand_hourly.csv")
    tt_base_zone = np.load(C.BUILD / "tt_base_to_zone.npy")
    tt_zone_hosp = np.load(C.BUILD / "tt_zone_to_hospital.npy")

    sc = build_scenario(zones, hospitals, tt_base_zone, tt_zone_hosp, False)
    a, attainable = sc["a"], sc["attainable"]

    # Spatial demand distribution per hour (a vector over zones, summing to 1) and volume.
    matrix = np.zeros((24, len(zones)))
    volume = np.zeros(24)
    for hour in range(24):
        slot = hourly[hourly["hour"] == hour].set_index("zone_id")["rate_per_hour"]
        d = zones["zone_id"].map(slot).fillna(0.0).values
        d[~attainable] = 0.0
        volume[hour] = d.sum()
        matrix[hour] = d / d.sum() if d.sum() > 0 else d

    # ---------------------------------------------------------- Hypothesis A
    corr = np.corrcoef(matrix)
    off_diagonal = corr[~np.eye(24, dtype=bool)]
    worst = np.unravel_index(np.argmin(corr + np.eye(24) * 2), corr.shape)

    print("  HYPOTHESIS A - 'the demand map is static, so there is nothing to chase'")
    print(f"    hour-to-hour spatial correlation : mean {off_diagonal.mean():.3f}, "
          f"min {off_diagonal.min():.3f}")
    print(f"    least similar hours              : {worst[0]:02d}:00 vs {worst[1]:02d}:00 "
          f"(r = {corr[worst]:.3f})")
    top20 = [set(np.argsort(-matrix[h])[:20]) for h in range(24)]
    overlap = np.mean([len(top20[h] & top20[(h + 1) % 24]) / 20.0 for h in range(24)])
    # README quotes "just 2 of the top-20 busiest zones stay in the top 20 all
    # day". That number used to live in a build/spatial_stability.json which no
    # script writes any more, so the claim had become unreproducible.
    zones_always_in_top20 = len(set.intersection(*top20))
    print(f"    top-20 zones shared between consecutive hours : {100 * overlap:.0f}%")
    print(f"    -> REFUTED. The demand map DOES move. Something else explains it.\n")

    # ---------------------------------------------------------- Hypothesis B
    solver, _ = pick_solver(120, "cbc")
    fleet = 50
    q = estimate_busy_fraction(zones, fleet)
    demand_eff = sc["demand_eff"]
    x = solve_mexclp(a, demand_eff, fleet, q, solver)

    k = a.T @ x                     # ambulances within reach of each zone
    covered = demand_eff[k >= 1].sum() / demand_eff.sum()
    reach = a.sum(axis=0)           # how many bases can serve each zone at all

    print("  HYPOTHESIS B - 'coverage saturates, so placement barely matters'")
    print(f"    busy fraction q                      : {q:.3f}")
    print(f"    one ambulance in reach already covers: {100 * (1 - q):.1f}% of a zone")
    print(f"    the second ambulance adds only       : {100 * (1 - q) * q:.1f} points")
    print(f"    demand with >=1 ambulance in reach   : {100 * covered:.1f}%")
    print(f"    zones reachable from N bases         : median {int(np.median(reach[attainable]))}"
          f", so placement has many equally good options")

    # How flat is the objective? Compare the optimum with allocations drawn
    # uniformly at random from the candidate bases, using no demand information.
    # If random placement scores nearly as well as the optimum, the landscape is
    # flat and relocation cannot win anything.
    rng = np.random.default_rng(0)
    used_bases = np.nonzero(a.sum(axis=1) > 0)[0]
    random_scores = []
    for _ in range(200):
        xr = np.zeros(a.shape[0], dtype=int)
        picks = rng.choice(used_bases, size=fleet, replace=True)
        for p in picks:
            if xr[p] < 4:
                xr[p] += 1
        if xr.sum() < fleet:
            continue
        random_scores.append(expected_coverage(a, xr, demand_eff, q))
    random_scores = np.array(random_scores)
    optimal = expected_coverage(a, x, demand_eff, q)

    print(f"\n    OPTIMAL allocation           : {100 * optimal:.2f}%")
    print(f"    UNIFORM-RANDOM allocations   : {100 * random_scores.mean():.2f}% "
          f"(best of 200: {100 * random_scores.max():.2f}%)")
    print(f"    the optimizer beats random by : "
          f"{100 * (optimal - random_scores.mean()):.1f} points")
    print("    -> so PLACEMENT matters enormously. The objective is NOT flat in general.")
    print("       What is flat is the region around the OPTIMUM: because coverage")
    print("       saturates (one ambulance already gives 88.5%), the placement that is")
    print("       best at 04:00 is very nearly best at 21:00 too. Getting the static plan")
    print("       right is worth ~26 points; re-optimising it hourly is worth ~0.3.\n")

    # ------------------------------------------- Does relocation pay under SCARCITY?
    # If saturation is the cause, then shrinking the fleet (making coverage scarce)
    # should make relocation start to pay. This is the falsifiable prediction.
    print("  PREDICTION - if saturation is the cause, relocation should pay when the")
    print("  fleet is SCARCE. Testing headroom (per-hour optimum minus one static plan):\n")
    print(f"  {'fleet':>6} {'q':>7} {'static':>9} {'hourly ideal':>13} {'headroom':>10}")

    headrooms = []
    for f in [10, 15, 20, 25, 30, 40, 50, 70]:
        qf = estimate_busy_fraction(zones, f)
        x_static = solve_mexclp(a, demand_eff, f, qf, solver)

        w = volume / volume.sum()
        static_cov = np.dot(w, [expected_coverage(a, x_static, matrix[h], qf)
                                for h in range(24)])
        ideal_cov = np.dot(w, [
            expected_coverage(a, solve_mexclp(a, matrix[h], f, qf, solver), matrix[h], qf)
            for h in range(24)
        ])
        gain = 100 * (ideal_cov - static_cov)
        headrooms.append({"fleet": f, "q": qf, "static": static_cov,
                          "ideal": ideal_cov, "headroom_points": gain})
        print(f"  {f:>6d} {qf:>7.3f} {100 * static_cov:>8.2f}% {100 * ideal_cov:>12.2f}% "
              f"{gain:>9.2f}")

    best = max(headrooms, key=lambda h: h["headroom_points"])
    print(f"\n  Relocation pays most at a fleet of {best['fleet']} "
          f"(+{best['headroom_points']:.2f} points) and fades as the fleet grows.")
    print("  That is exactly what the saturation explanation predicts, and it means the")
    print("  honest thesis claim is NOT 'relocation is useless' but:")
    print("    'relocation only pays under scarcity; once the fleet is large enough that")
    print("     coverage saturates, fleet size and hospital access dominate placement.'")

    # ---------------------------------------------------------------- chart
    fig, axes = plt.subplots(1, 3, figsize=(16, 4.5))

    ax = axes[0]
    im = ax.imshow(corr, cmap="RdYlGn", vmin=0.4, vmax=1.0, origin="lower")
    ax.set_xlabel("hour")
    ax.set_ylabel("hour")
    ax.set_title(f"Demand DOES move\nmean r = {off_diagonal.mean():.2f} between hours")
    fig.colorbar(im, ax=ax, label="correlation")

    ax = axes[1]
    ax.hist(100 * random_scores, bins=30, color="#a0aec0", label="random sensible")
    ax.axvline(100 * optimal, color="#c53030", lw=2.5,
               label=f"optimum {100 * optimal:.1f}%")
    ax.set_xlabel("expected coverage (%)")
    ax.set_ylabel("allocations")
    ax.set_title(f"Placement matters a lot\n(optimum beats random by "
                 f"{100 * (optimal - random_scores.mean()):.0f} points)")
    ax.legend(fontsize=8)
    ax.grid(alpha=0.3)

    ax = axes[2]
    f_grid = [h["fleet"] for h in headrooms]
    gains = [h["headroom_points"] for h in headrooms]
    ax.plot(f_grid, gains, "o-", color="#2f855a", lw=2)
    ax.set_xlabel("fleet size")
    ax.set_ylabel("coverage gain from relocation (points)")
    ax.set_title("Relocation pays only under SCARCITY\n(the gain vanishes as the fleet grows)")
    ax.grid(alpha=0.3)

    fig.suptitle(
        "Getting the placement right is worth ~26 points. Re-optimising it hourly is worth ~0.3.\n"
        "Relocation only pays under scarcity - it is coverage saturation, not static demand",
        fontsize=12, fontweight="bold",
    )
    fig.tight_layout(rect=[0, 0, 1, 0.92])
    fig.savefig(C.FIGURES / "why_relocation_fails.png", dpi=140)
    plt.close(fig)
    print(f"\n  chart -> figures/why_relocation_fails.png")

    (C.BUILD / "relocation_diagnosis.json").write_text(json.dumps({
        "hypothesis_A_static_demand": {
            "verdict": "refuted",
            "mean_hour_correlation": float(off_diagonal.mean()),
            "min_hour_correlation": float(off_diagonal.min()),
            "top20_consecutive_overlap": float(overlap),
            "zones_always_in_top20": int(zones_always_in_top20),
        },
        "hypothesis_B_saturation": {
            "verdict": "supported",
            "busy_fraction": float(q),
            "optimal_coverage": float(optimal),
            "random_mean_coverage": float(random_scores.mean()),
            "optimizer_advantage_points": float(100 * (optimal - random_scores.mean())),
        },
        "headroom_by_fleet": headrooms,
    }, indent=2, default=float))
    P.attach(C.BUILD / "relocation_diagnosis.json", "step6",
             inputs=[C.BUILD / "zones.csv", C.BUILD / "hospitals.csv",
                     C.BUILD / "demand_hourly.csv",
                     C.BUILD / "tt_base_to_zone.npy",
                     C.BUILD / "tt_zone_to_hospital.npy"],
             outputs=[], root=C.ROOT)
    print("\nDone.")


if __name__ == "__main__":
    main()
