"""Refit the travel-time model on REAL AMBULANCE runs, and say what changes.

WHY THIS EXISTS
---------------
`step3_traveltime.py` fits `travel_minutes = turnout + slope * straight_line_km` against
**police** dispatch-to-on-scene durations, because when it was written no ambulance data
existed anywhere in the project — an absence audited across 3,132,817 rows and recorded in
PROJECT_STATUS_LIVE.md. Every coverage number downstream inherits that substitution: the
30-minute chain, the T_i budgets, the fleet sweep, the 42.8% uncoverable figure.

`datasets/ambulance-2018.xlsx` is 199,391 real CATS ambulance dispatches with response
times. The substitution is no longer necessary, and it turns out not to have been harmless.

WHAT THIS DOES BETTER THAN THE ORIGINAL FIT
-------------------------------------------
The police calibration could not join its two samples: distances came from 2,270
georeferenced crashes and times from 5,074 dispatch records, different datasets with no
common key. So it matched them by QUANTILE — assuming the q-th percentile distance
corresponds to the q-th percentile time. That is a sound order-statistics fit and it is
strictly weaker than what is possible here.

The ambulance rows carry LAT, LONG **and** response time on the same row. So distance and
time can be paired PER INCIDENT. Both fits are reported below:

  * DIRECT   — per-row regression on paired (km, minutes). Only possible with this data.
  * QUANTILE — the original method, rerun on ambulance times, so the change attributable
               to the DATA can be separated from the change attributable to the METHOD.

Nothing is written unless --write is passed.

    python coverage-optimizer/recalibrate_on_ambulances.py           # report only
    python coverage-optimizer/recalibrate_on_ambulances.py --write   # update build/
"""
import json
import sys

import numpy as np
import pandas as pd
from scipy import optimize

import config as C
from step3_traveltime import haversine_matrix, TRAVEL_DOMINATED_QUANTILE

AMBULANCE_XLSX = C.ROOT / "datasets" / "ambulance-2018.xlsx"


def load_ambulance_runs(zones: pd.DataFrame) -> pd.DataFrame:
    """Real ambulance runs with a usable coordinate and a usable response time."""
    d = pd.read_excel(AMBULANCE_XLSX, sheet_name="all")
    d.columns = [str(c).strip() for c in d.columns]

    # LAT/LONG carry the literal string "Any" on rows with no fix — to_numeric drops them.
    lat = pd.to_numeric(d["LAT"], errors="coerce")
    lon = pd.to_numeric(d["LONG"], errors="coerce")
    rt = pd.to_numeric(d["Response time (in secs)"], errors="coerce") / 60.0
    pre = pd.to_numeric(d["Pre-travel delay (in secs)"], errors="coerce") / 60.0

    out = pd.DataFrame({"lat": lat, "lon": lon, "response_min": rt,
                        "pretravel_min": pre}).dropna()

    bbox = C.DELHI_BBOX
    inside = (out["lat"].between(bbox["lat_min"], bbox["lat_max"])
              & out["lon"].between(bbox["lon_min"], bbox["lon_max"]))
    out = out.loc[inside]

    # A zero or negative response time is a recording artefact, not a trip. The p99.9 cut
    # removes a handful of multi-hour outliers that are plainly not travel.
    out = out[(out["response_min"] > 0) & (out["response_min"] < out["response_min"].quantile(0.999))]
    return out.reset_index(drop=True)


def fit(d_km: np.ndarray, t_min: np.ndarray) -> tuple[float, float, float]:
    """Bounded least squares, identical bounds to step3: turnout [0,5], slope [0.1,30]."""
    def residual(theta):
        return theta[0] + theta[1] * d_km - t_min

    sol = optimize.least_squares(residual, x0=[1.0, 5.0], bounds=([0.0, 0.1], [5.0, 30.0]))
    turnout, slope = float(sol.x[0]), float(sol.x[1])
    pred = turnout + slope * d_km
    ss_res = float(np.sum((t_min - pred) ** 2))
    ss_tot = float(np.sum((t_min - t_min.mean()) ** 2))
    return turnout, slope, (1.0 - ss_res / ss_tot if ss_tot > 0 else float("nan"))


def main() -> None:
    write = "--write" in sys.argv
    zones = pd.read_csv(C.BUILD / "zones.csv")
    runs = load_ambulance_runs(zones)

    # Distance from each ambulance incident to its nearest candidate base (the 174
    # stations), which is exactly the quantity the police fit approximated with crashes.
    dist = haversine_matrix(runs["lat"], runs["lon"], zones["lat"], zones["lon"]).min(axis=1)
    t = runs["response_min"].values

    print("=" * 78)
    print("RECALIBRATION ON REAL AMBULANCE RUNS")
    print("=" * 78)
    print(f"  usable runs (coords + time, inside Delhi): {len(runs):,}")
    print(f"  median incident -> nearest station : {np.median(dist):.2f} km")
    print(f"  median response time               : {np.median(t):.2f} min")
    print(f"  median pre-travel (turnout)        : {runs['pretravel_min'].median():.2f} min")

    # --- fit A: quantile matching, the original method, on ambulance times -------------
    q = np.arange(0.05, 0.96, 0.01)
    d_all, t_all = np.quantile(dist, q), np.quantile(t, q)
    m = q <= TRAVEL_DOMINATED_QUANTILE
    qt_turnout, qt_slope, qt_r2 = fit(d_all[m], t_all[m])

    # --- fit B: direct per-row, only possible because these share a row ----------------
    trav = dist <= np.quantile(dist, TRAVEL_DOMINATED_QUANTILE)
    dr_turnout, dr_slope, dr_r2 = fit(dist[trav], t[trav])

    old = json.loads((C.BUILD / "traveltime_params.json").read_text())
    print("\n  model              turnout   min/km   km/h     R2    source")
    print("  " + "-" * 72)
    print(f"  police (current)   {old['turnout_min']:6.2f}   {old['minutes_per_straightline_km']:6.2f}  "
          f"{old['effective_speed_kmh']:5.1f}  {old['r_squared_travel_region']:.3f}   "
          f"{old['n_response_times']:,} police times")
    print(f"  ambulance/quantile {qt_turnout:6.2f}   {qt_slope:6.2f}  "
          f"{60*C.DEFAULT_DETOUR_FACTOR/qt_slope:5.1f}  {qt_r2:.3f}   {len(t):,} ambulance times")
    print(f"  ambulance/direct   {dr_turnout:6.2f}   {dr_slope:6.2f}  "
          f"{60*C.DEFAULT_DETOUR_FACTOR/dr_slope:5.1f}  {dr_r2:.3f}   per-row paired")

    # The DIRECT fit is the one to adopt: same data, no order-statistics assumption.
    turnout, slope, r2 = dr_turnout, dr_slope, dr_r2

    params = {
        "turnout_min": turnout,
        "minutes_per_straightline_km": slope,
        "detour_factor": C.DEFAULT_DETOUR_FACTOR,
        "effective_speed_kmh": 60.0 * C.DEFAULT_DETOUR_FACTOR / slope,
        "r_squared_travel_region": r2,
        "fitted_up_to_quantile": TRAVEL_DOMINATED_QUANTILE,
        "n_response_times": int(len(t)),
        "incident_dist_median_km": float(np.median(dist)),
        "response_median_min": float(np.median(t)),
        "observed_pretravel_median_min": float(runs["pretravel_min"].median()),
        "model_predicted_median_min": float(turnout + slope * np.median(dist)),
        "fit_method": "direct per-row (lat/lon and response time share a row)",
        "calibration_source": "datasets/ambulance-2018.xlsx (real CATS dispatches)",
        "note": ("Refit on REAL AMBULANCE runs. The previous model was fitted to POLICE "
                 "dispatch-to-on-scene times because no ambulance data existed in the "
                 "project when step3 was written."),
    }

    # --- what it does to the T_i budgets, which is what actually matters --------------
    hosp = pd.read_csv(C.BUILD / "hospitals.csv")
    d_zh = haversine_matrix(zones["lat"], zones["lon"], hosp["lat"], hosp["lon"])
    w = zones["demand_weight"].values
    print("\n  effect on the 30-minute chain (T_i = 30 - 10 on-scene - hospital leg):")
    print("  scenario                     model      Ti median   uncoverable demand")
    print("  " + "-" * 72)
    for label, mask in (("all OSM hospitals (990)", np.ones(len(hosp), bool)),
                        ("emergency-capable (38)", hosp["has_emergency_tag"].values.astype(bool))):
        for name, pr in (("police", old), ("ambulance", params)):
            tt = pr["turnout_min"] + d_zh * pr["minutes_per_straightline_km"]
            near = tt[:, mask].min(axis=1)
            budget = C.TOTAL_BUDGET_MIN - C.ON_SCENE_MIN - near
            unc = budget <= 0
            print(f"  {label:28} {name:10} {np.median(budget):8.2f}   "
                  f"{100*w[unc].sum():6.2f}%  ({int(unc.sum())} of {len(zones)} zones)")

    if write:
        (C.BUILD / "traveltime_params.json").write_text(json.dumps(params, indent=2))
        bases = zones[["zone_id", "station_name", "lat", "lon"]].rename(
            columns={"zone_id": "base_id"})
        bases.to_csv(C.BUILD / "bases.csv", index=False)
        d_bz = haversine_matrix(bases["lat"], bases["lon"], zones["lat"], zones["lon"])
        np.save(C.BUILD / "tt_base_to_zone.npy", turnout + d_bz * slope)
        tt_zh = turnout + d_zh * slope
        np.save(C.BUILD / "tt_zone_to_hospital.npy", tt_zh)
        near = tt_zh.min(axis=1)
        idx = tt_zh.argmin(axis=1)
        budget = C.TOTAL_BUDGET_MIN - C.ON_SCENE_MIN - near
        out = zones[["zone_id", "station_name", "lat", "lon", "demand_weight"]].copy()
        out["nearest_hospital_id"] = hosp["hospital_id"].values[idx]
        out["nearest_hospital_name"] = hosp["name"].values[idx]
        out["hospital_time_min"] = near
        out["time_budget_Ti_min"] = budget
        out.to_csv(C.BUILD / "zone_hospital_time.csv", index=False)
        np.save(C.BUILD / "time_budget_Ti.npy", budget)
        print("\n  WROTE traveltime_params.json, bases.csv, both tt matrices, "
              "zone_hospital_time.csv, time_budget_Ti.npy")
        print("  Steps 4-6 must be re-run; their stored results now describe the old model.")
    else:
        print("\n  (report only — pass --write to update build/)")


if __name__ == "__main__":
    main()
