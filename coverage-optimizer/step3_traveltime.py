"""
Step 3 - Calibrate the travel-time model, then build the travel-time matrices.

Why calibrate at all
--------------------
Every covering model consumes a matrix of travel times. If those times are
invented, every coverage number downstream is fiction. Schmid & Doerner (EJOR
2010) showed that using flat average travel times overstates coverage by ~24% at
peak. So the travel-time model here is fitted to real Delhi observations.

The calibration
---------------
Two independent real distributions are available, and neither alone is enough:

  * DISTANCES - 2,270 georeferenced fatal crashes (Police Data_Delhi.xlsx). For
    each, the straight-line distance to the nearest police station is computed.
    This is a real sample of "how far is an incident from the unit that serves it".

  * TIMES - 5,074 real dispatch-to-on-scene durations (2018 dispatch log). This is
    a real sample of "how long that trip actually took".

The two samples are not row-joinable (different datasets), so they are matched by
QUANTILE: the q-th percentile distance is assumed to correspond to the q-th
percentile time. Fitting a line through those paired quantiles gives

    travel_minutes = overhead + (detour_factor * straight_line_km) / speed_kmh

This is an order-statistics fit. It assumes only that longer trips take longer -
that the rank ordering of distance and time agrees - which is far weaker than
assuming a speed outright.

Outputs
-------
  build/traveltime_params.json  - fitted overhead, speed, detour factor
  build/tt_base_to_zone.npy     - travel time, candidate base  -> demand zone
  build/tt_zone_to_hospital.npy - travel time, demand zone     -> hospital
  build/zone_hospital_time.csv  - per zone: nearest hospital and the time to it
  figures/calibration.png       - the fit, so it can be inspected not trusted

Run:  python coverage-optimizer/step3_traveltime.py
"""
import json

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy import optimize

import config as C
import provenance as P

EARTH_RADIUS_KM = 6371.0


def haversine_matrix(lat_a, lon_a, lat_b, lon_b):
    """Great-circle distance in km between every point in A and every point in B.
    Returns an (len(A), len(B)) matrix."""
    lat_a = np.radians(np.asarray(lat_a, dtype=float))[:, None]
    lon_a = np.radians(np.asarray(lon_a, dtype=float))[:, None]
    lat_b = np.radians(np.asarray(lat_b, dtype=float))[None, :]
    lon_b = np.radians(np.asarray(lon_b, dtype=float))[None, :]

    dlat = lat_b - lat_a
    dlon = lon_b - lon_a
    h = np.sin(dlat / 2) ** 2 + np.cos(lat_a) * np.cos(lat_b) * np.sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_KM * np.arcsin(np.sqrt(np.clip(h, 0, 1)))


def load_crash_points():
    crashes = pd.read_excel(C.CRASHES_XLSX, sheet_name="roaddetails")
    # 'Lattitute' is stored as a string with a trailing comma, e.g. "28.602928, "
    lat = pd.to_numeric(
        crashes["Lattitute"].astype(str).str.replace(",", "", regex=False).str.strip(),
        errors="coerce",
    )
    lon = pd.to_numeric(
        crashes["Longitude"].astype(str).str.replace(",", "", regex=False).str.strip(),
        errors="coerce",
    )
    points = pd.DataFrame({"lat": lat, "lon": lon}).dropna()

    bbox = C.DELHI_BBOX
    inside = (
        points["lat"].between(bbox["lat_min"], bbox["lat_max"])
        & points["lon"].between(bbox["lon_min"], bbox["lon_max"])
    )
    return points.loc[inside].reset_index(drop=True)


# Above this quantile the response-time distribution stops tracking distance and is
# dominated by queueing (no unit free). Fitting past it would bake unit-unavailability
# into the TRAVEL matrix - and MEXCLP already models unavailability separately via the
# busy fraction q, so the delay would be counted twice. See the docstring and
# figures/calibration.png: implied min/km is flat (~5.7) up to q=0.6, then explodes.
TRAVEL_DOMINATED_QUANTILE = 0.60


def calibrate(zones, crashes, response_times):
    """Fit travel_minutes = turnout + minutes_per_km * straight_line_km.

    Fitted only over the travel-dominated quantiles, with turnout constrained to be
    non-negative (a mobilisation time cannot be less than zero).
    """
    # Real distance sample: each crash to its nearest police station.
    dist = haversine_matrix(
        crashes["lat"], crashes["lon"], zones["lat"], zones["lon"]
    ).min(axis=1)

    # Pair the two distributions by quantile.
    quantiles = np.arange(0.05, 0.96, 0.01)
    d_all = np.quantile(dist, quantiles)
    t_all = np.quantile(response_times, quantiles)

    fit_mask = quantiles <= TRAVEL_DOMINATED_QUANTILE
    d_q, t_q = d_all[fit_mask], t_all[fit_mask]

    # Bounded least squares: turnout in [0, 5] min, slope in [0.1, 30] min/km.
    def residual(theta):
        return theta[0] + theta[1] * d_q - t_q

    solution = optimize.least_squares(
        residual, x0=[1.0, 5.0], bounds=([0.0, 0.1], [5.0, 30.0])
    )
    turnout, minutes_per_km = float(solution.x[0]), float(solution.x[1])

    predicted = turnout + minutes_per_km * d_q
    ss_res = float(np.sum((t_q - predicted) ** 2))
    ss_tot = float(np.sum((t_q - t_q.mean()) ** 2))
    r_squared = 1.0 - ss_res / ss_tot if ss_tot > 0 else float("nan")

    # Split minutes-per-straight-line-km into a detour factor and an effective speed.
    # The two are not separately identifiable from this fit, so the detour factor is
    # fixed at the standard urban value and the speed is derived from it.
    detour = C.DEFAULT_DETOUR_FACTOR
    speed_kmh = 60.0 * detour / minutes_per_km

    # Everything the model does NOT explain is queueing/mobilisation delay. Quantifying
    # it here keeps it visible, and gives the simulator a delay distribution to sample.
    model_on_median = turnout + minutes_per_km * float(np.median(dist))
    queue_delay_p90 = float(np.quantile(response_times, 0.9)) - (
        turnout + minutes_per_km * float(np.quantile(dist, 0.9))
    )

    return {
        "turnout_min": turnout,
        "minutes_per_straightline_km": minutes_per_km,
        "detour_factor": detour,
        "effective_speed_kmh": speed_kmh,
        "r_squared_travel_region": r_squared,
        "fitted_up_to_quantile": TRAVEL_DOMINATED_QUANTILE,
        "n_crashes": int(len(dist)),
        "n_response_times": int(len(response_times)),
        "crash_dist_median_km": float(np.median(dist)),
        "response_median_min": float(np.median(response_times)),
        "model_predicted_median_min": model_on_median,
        "unexplained_delay_at_p90_min": queue_delay_p90,
        "note": (
            "Fitted only on travel-dominated quantiles (<=0.60). The upper tail of the "
            "observed response times is queueing, not travel, and is modelled separately "
            "by the busy fraction q in MEXCLP and by the simulator."
        ),
    }, dist, d_all, t_all, d_q, t_q, (turnout, minutes_per_km)


def travel_minutes(dist_km, params):
    return params["turnout_min"] + dist_km * params["minutes_per_straightline_km"]


def plot_calibration(d_all, t_all, d_q, t_q, coeffs, params, dist, response_times):
    turnout, slope = coeffs
    fig, axes = plt.subplots(1, 3, figsize=(15.5, 4.4))

    # Panel 1 - the fit, showing which points were used and which were excluded.
    ax = axes[0]
    ax.scatter(d_all, t_all, s=16, color="#cbd5e0", label="excluded (queueing tail)")
    ax.scatter(d_q, t_q, s=20, color="#2b6cb0", label="fitted (travel-dominated)")
    xs = np.linspace(0, d_all.max() * 1.05, 50)
    ax.plot(
        xs,
        turnout + slope * xs,
        color="#c53030",
        lw=2,
        label=(
            f"t = {turnout:.2f} + {slope:.2f}/km\n"
            f"R2 = {params['r_squared_travel_region']:.3f} "
            f"({params['effective_speed_kmh']:.0f} km/h)"
        ),
    )
    ax.set_xlabel("straight-line distance to nearest station (km)")
    ax.set_ylabel("dispatch to on-scene (min)")
    ax.set_title("Travel-time calibration\n(quantile matching, real Delhi data)")
    ax.legend(fontsize=7.5, loc="upper left")
    ax.grid(alpha=0.3)

    # Panel 2 - the tell: implied min/km is flat, then explodes. That break is queueing.
    ax = axes[1]
    quantiles = np.arange(0.05, 0.96, 0.01)
    implied = t_all / np.maximum(d_all, 1e-6)
    ax.plot(quantiles, implied, color="#2b6cb0", lw=2)
    ax.axvline(
        params["fitted_up_to_quantile"],
        color="#c53030",
        ls="--",
        label=f"fit cutoff (q={params['fitted_up_to_quantile']})",
    )
    ax.axhline(slope, color="#2f855a", ls=":", label=f"fitted {slope:.1f} min/km")
    ax.set_xlabel("quantile")
    ax.set_ylabel("implied minutes per km")
    ax.set_title("Why the tail is excluded\n(flat = travel; rising = queueing)")
    ax.legend(fontsize=7.5)
    ax.grid(alpha=0.3)

    # Panel 3 - observed times vs what the travel model alone predicts.
    ax = axes[2]
    ax.hist(
        response_times, bins=60, range=(0, 90), color="#2f855a", alpha=0.8,
        label=f"observed (n={len(response_times):,})",
    )
    ax.axvline(
        np.median(response_times), color="#c53030", ls="--",
        label=f"observed median {np.median(response_times):.0f} min",
    )
    ax.axvline(
        params["model_predicted_median_min"], color="#2b6cb0", ls="-",
        label=f"model median {params['model_predicted_median_min']:.1f} min",
    )
    ax.set_xlabel("minutes")
    ax.set_title("Observed response times\n(travel model reproduces the median)")
    ax.legend(fontsize=7.5)
    ax.grid(alpha=0.3)

    fig.tight_layout()
    fig.savefig(C.FIGURES / "calibration.png", dpi=140)
    plt.close(fig)


def main():
    print("Step 3 - travel-time calibration and matrices\n")

    zones = pd.read_csv(C.BUILD / "zones.csv")
    hospitals = pd.read_csv(C.BUILD / "hospitals.csv")
    response_times = pd.read_csv(C.BUILD / "response_times.csv")["response_min"].values
    crashes = load_crash_points()

    print(f"  zones                : {len(zones)}")
    print(f"  hospitals            : {len(hospitals)}")
    print(f"  georeferenced crashes: {len(crashes):,}")
    print(f"  real response times  : {len(response_times):,}")

    # ---------------------------------------------------------------- calibrate
    params, dist, d_all, t_all, d_q, t_q, coeffs = calibrate(
        zones, crashes, response_times
    )

    print("\n  --- calibrated travel-time model ---")
    print(f"  travel_min = {params['turnout_min']:.2f} + "
          f"{params['minutes_per_straightline_km']:.2f} x straight_line_km")
    print(f"  fitted on quantiles  : <= {params['fitted_up_to_quantile']} "
          f"(travel-dominated; the tail above is queueing, not travel)")
    print(f"  fit quality (R2)     : {params['r_squared_travel_region']:.3f}")
    print(f"  turnout time         : {params['turnout_min']:.1f} min")
    print(f"  implied road speed   : {params['effective_speed_kmh']:.1f} km/h "
          f"(at detour factor {params['detour_factor']})")
    print(f"  median crash-station : {params['crash_dist_median_km']:.2f} km")
    print(f"  IN-SAMPLE FIT: model median {params['model_predicted_median_min']:.1f} min "
          f"vs observed {params['response_median_min']:.1f} min (median sits inside the "
          f"fitted <= {params['fitted_up_to_quantile']} window, so this is fit quality, "
          f"not a held-out validation)")
    print(f"  queueing delay at p90: {params['unexplained_delay_at_p90_min']:.1f} min "
          f"(handled by busy-fraction q, NOT by the travel matrix)")

    speed = params["effective_speed_kmh"]
    if not 8.0 <= speed <= 45.0:
        print(f"  ! WARNING: implied speed {speed:.1f} km/h is outside a plausible "
              f"urban range - check the calibration before trusting coverage numbers.")

    (C.BUILD / "traveltime_params.json").write_text(json.dumps(params, indent=2))
    plot_calibration(d_all, t_all, d_q, t_q, coeffs, params, dist, response_times)
    print(f"  calibration chart    -> figures/calibration.png")

    # ---------------------------------------------------------------- matrices
    # Candidate ambulance bases: the 174 police stations are used as candidate
    # sites. They are real, geographically sensible facilities spread across the
    # city, and using them avoids inventing locations out of thin air.
    bases = zones[["zone_id", "station_name", "lat", "lon"]].copy()
    bases = bases.rename(columns={"zone_id": "base_id"})
    bases.to_csv(C.BUILD / "bases.csv", index=False)

    d_base_zone = haversine_matrix(bases["lat"], bases["lon"], zones["lat"], zones["lon"])
    tt_base_zone = travel_minutes(d_base_zone, params)
    np.save(C.BUILD / "tt_base_to_zone.npy", tt_base_zone)

    d_zone_hosp = haversine_matrix(
        zones["lat"], zones["lon"], hospitals["lat"], hospitals["lon"]
    )
    tt_zone_hosp = travel_minutes(d_zone_hosp, params)
    np.save(C.BUILD / "tt_zone_to_hospital.npy", tt_zone_hosp)

    print(f"\n  tt_base_to_zone      : {tt_base_zone.shape}  -> build/tt_base_to_zone.npy")
    print(f"  tt_zone_to_hospital  : {tt_zone_hosp.shape}  -> build/tt_zone_to_hospital.npy")

    # ---------------------------------------------------------------- the T_i budget
    # This is the key step. The hospital leg does not depend on WHICH base the
    # ambulance came from, so it can be folded into a per-zone time budget:
    #
    #     T_i = TOTAL_BUDGET - ON_SCENE - time(zone i -> its nearest hospital)
    #
    # A zone is then "covered" by base j iff tt_base_to_zone[j, i] <= T_i.
    # The two-leg constraint has collapsed into a covering problem with a
    # DIFFERENT RADIUS PER ZONE - and every classical model works unchanged.
    for label, mask in (
        ("all hospitals", np.ones(len(hospitals), dtype=bool)),
        ("emergency-tagged only", hospitals["has_emergency_tag"].values.astype(bool)),
    ):
        if mask.sum() == 0:
            continue
        sub = tt_zone_hosp[:, mask]
        nearest_time = sub.min(axis=1)
        nearest_idx = np.where(mask)[0][sub.argmin(axis=1)]
        budget = C.TOTAL_BUDGET_MIN - C.ON_SCENE_MIN - nearest_time

        weight = zones["demand_weight"].values
        uncoverable = budget <= 0
        print(f"\n  --- time budget T_i, using {label} ({int(mask.sum())} facilities) ---")
        print(f"  nearest-hospital time : median {np.median(nearest_time):.1f} min, "
              f"max {nearest_time.max():.1f} min")
        print(f"  T_i                   : median {np.median(budget):.1f} min, "
              f"min {budget.min():.1f} min")
        print(f"  UNCOVERABLE zones     : {int(uncoverable.sum())} of {len(zones)}"
              f"  ({100 * weight[uncoverable].sum():.2f}% of demand)")
        print("     (T_i <= 0: the 30-min chain fails no matter where the ambulance parks)")

        if label == "all hospitals":
            out = zones[["zone_id", "station_name", "lat", "lon", "demand_weight"]].copy()
            out["nearest_hospital_id"] = hospitals["hospital_id"].values[nearest_idx]
            out["nearest_hospital_name"] = hospitals["name"].values[nearest_idx]
            out["hospital_time_min"] = nearest_time
            out["time_budget_Ti_min"] = budget
            out.to_csv(C.BUILD / "zone_hospital_time.csv", index=False)
            np.save(C.BUILD / "time_budget_Ti.npy", budget)
            print("  per-zone budgets      -> build/zone_hospital_time.csv")

    P.attach(C.BUILD / "traveltime_params.json", "step3",
             inputs=[C.BUILD / "zones.csv", C.BUILD / "hospitals.csv",
                     C.BUILD / "response_times.csv", C.CRASHES_XLSX],
             outputs=[C.BUILD / "bases.csv", C.BUILD / "tt_base_to_zone.npy",
                      C.BUILD / "tt_zone_to_hospital.npy",
                      C.BUILD / "zone_hospital_time.csv",
                      C.BUILD / "time_budget_Ti.npy"],
             root=C.ROOT)
    print("\nDone.")


if __name__ == "__main__":
    main()
