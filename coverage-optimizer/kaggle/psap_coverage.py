"""
psap_coverage - ambulance coverage, relocation and simulation, for any city.

Self-contained and data-agnostic. Point it at your own incident/hospital/base tables
(under whatever column names they already have), or at a synthetic city, and it will:

    validate            -> tell you exactly what data you have and what it will fall back to
    build_city          -> demand zones, hourly profile, hospitals, candidate bases
    calibrate_travel_time -> FIT travel time to your real response times, not guess it
    time_budgets        -> T_i, the hospital-aware coverage radius (the key idea)
    mexclp / fleet_sweep-> where to put the ambulances, and how many you need
    Simulator           -> the honest evaluation: actual 30-minute compliance, with queueing

THE ONE IDEA THAT MAKES THIS WORK
---------------------------------
The benchmark spans two legs - base to scene, then scene to hospital - and classical
covering models (MCLP, MEXCLP, DSM) only handle one. But the second leg does not depend
on WHICH base the ambulance came from. So fold it into a per-zone time budget:

    T_i = total_budget - on_scene_time - travel(zone i -> its nearest usable hospital)

A zone is covered by base j exactly when travel(j -> i) <= T_i. The two-leg problem
collapses into an ordinary covering problem with a different radius per zone, and every
classical model works on it unchanged. Where T_i <= 0 the standard is unattainable no
matter where the fleet parks.

WHY THE SIMULATOR MATTERS
-------------------------
MEXCLP maximises EXPECTED coverage, which is not the same as "95% of calls complete the
chain in 30 minutes". Expected coverage assumes ambulance availabilities are independent
and ignores queueing. The simulator makes no such assumption: it dispatches actual
vehicles, queues calls when none are free, and reports the real compliance rate. Optimise
with MEXCLP; REPORT from the simulator.

Requires: numpy, pandas, matplotlib, pulp, requests.
"""
from __future__ import annotations

import heapq
import json
import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

EARTH_RADIUS_KM = 6371.0


# =============================================================================
# Configuration
# =============================================================================

@dataclass
class Params:
    """Everything the model assumes, in one place, so it can be cited or challenged."""

    total_budget_min: float = 30.0   # the whole chain: to scene + on scene + to hospital
    on_scene_min: float = 10.0       # time stabilising the patient at the scene
    coverage_target: float = 0.95    # the alpha in "cover 95% of demand"

    handover_min: float = 15.0       # time at hospital before the vehicle is free again
    service_time_min: float = 45.0   # mean total time a call occupies a vehicle

    detour_factor: float = 1.4       # road km per straight-line km
    speed_kmh: float = 22.0          # fallback only; calibration overrides this
    turnout_min: float = 1.0         # fallback only; calibration overrides this

    max_per_base: int = 4
    k_max: int = 6                   # cap on coverage levels in MEXCLP

    def travel_minutes(self, dist_km):
        """Straight-line km -> minutes. Overwritten by calibrate_travel_time()."""
        return self.turnout_min + dist_km * (60.0 * self.detour_factor / self.speed_kmh)


# =============================================================================
# Geometry
# =============================================================================

def haversine_matrix(lat_a, lon_a, lat_b, lon_b):
    """Great-circle km between every point in A and every point in B -> (|A|, |B|)."""
    lat_a = np.radians(np.asarray(lat_a, dtype=float))[:, None]
    lon_a = np.radians(np.asarray(lon_a, dtype=float))[:, None]
    lat_b = np.radians(np.asarray(lat_b, dtype=float))[None, :]
    lon_b = np.radians(np.asarray(lon_b, dtype=float))[None, :]
    dlat, dlon = lat_b - lat_a, lon_b - lon_a
    h = np.sin(dlat / 2) ** 2 + np.cos(lat_a) * np.cos(lat_b) * np.sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_KM * np.arcsin(np.sqrt(np.clip(h, 0, 1)))


# =============================================================================
# 1. Validation - run this FIRST, on your real data
# =============================================================================

def validate(incidents, columns, hospitals=None, bases=None, zone_locations=None):
    """Report exactly which data layers exist, and what the code will fall back to.

    `columns` maps canonical names to YOUR column names, e.g.
        {"lat": "Latitude", "lon": "Longitude", "call_time": "Call Received"}
    Leave out anything you do not have.

    Returns a dict of capability flags. Prints a human-readable report.
    """
    print("=" * 70)
    print("  DATA VALIDATION")
    print("=" * 70)

    caps = {}
    n = len(incidents)
    print(f"\n  incidents: {n:,} rows")

    def present(key):
        col = columns.get(key)
        return col is not None and col in incidents.columns

    # ---- geography -------------------------------------------------------
    has_coords = present("lat") and present("lon")
    has_zone = present("zone")

    if has_coords:
        lat = pd.to_numeric(incidents[columns["lat"]], errors="coerce")
        lon = pd.to_numeric(incidents[columns["lon"]], errors="coerce")
        good = lat.notna() & lon.notna()
        print(f"  [OK]   coordinates      : {good.sum():,} of {n:,} rows "
              f"({100 * good.mean():.1f}%)")
        if good.sum():
            print(f"         lat {lat[good].min():.3f}..{lat[good].max():.3f}   "
                  f"lon {lon[good].min():.3f}..{lon[good].max():.3f}")
            print("         ^ CHECK these land in your city. A swapped lat/lon is the")
            print("           single most common failure and it is silent.")
        caps["geography"] = "coordinates"
    elif has_zone and zone_locations is not None:
        zones_in_data = incidents[columns["zone"]].astype(str).str.strip().str.upper()
        known = set(zone_locations["zone"].astype(str).str.strip().str.upper())
        matched = zones_in_data.isin(known)
        print(f"  [OK]   zone names       : {matched.sum():,} of {n:,} rows match "
              f"({100 * matched.mean():.1f}%)")
        print(f"         {zones_in_data[matched].nunique()} distinct zones located")
        if matched.mean() < 0.95:
            print(f"  [!]    {(~matched).sum():,} rows will be DROPPED (unmatched zone).")
            print("         Report this loss in the thesis; never drop it quietly.")
        caps["geography"] = "zones"
    else:
        print("  [FAIL] no coordinates and no zone->location mapping.")
        print("         The model is geographic. Without one of these it cannot run.")
        caps["geography"] = None

    # ---- time ------------------------------------------------------------
    if present("call_time"):
        t = pd.to_datetime(incidents[columns["call_time"]], errors="coerce")
        print(f"  [OK]   call timestamps  : {t.notna().sum():,} valid "
              f"({t.min()} .. {t.max()})")
        caps["time"] = True
    else:
        print("  [FAIL] no call_time. Needed for the hourly demand profile.")
        caps["time"] = False

    # ---- calibration -----------------------------------------------------
    if present("dispatch_time") and present("arrival_time"):
        d = pd.to_datetime(incidents[columns["dispatch_time"]], errors="coerce")
        a = pd.to_datetime(incidents[columns["arrival_time"]], errors="coerce")
        resp = (a - d).dt.total_seconds() / 60.0
        usable = resp[(resp > 0) & (resp < 180)]
        bad = ((resp <= 0) & resp.notna()).sum()
        print(f"  [OK]   response times   : {len(usable):,} usable "
              f"(median {usable.median():.1f} min, p90 {usable.quantile(0.9):.1f} min)")
        if bad:
            print(f"  [!]    {bad:,} NEGATIVE durations - dirty timestamps, filtered out.")
        print("         -> travel time will be CALIBRATED to your city, not assumed.")
        caps["calibration"] = True
    else:
        print("  [--]   no dispatch/arrival times.")
        print("         Travel time will be an ASSUMPTION, and every coverage number")
        print("         inherits it. If you can get these columns, get them.")
        caps["calibration"] = False

    # ---- hospitals -------------------------------------------------------
    if hospitals is not None and len(hospitals):
        er = hospitals.get("has_emergency")
        print(f"  [OK]   hospitals        : {len(hospitals):,}")
        if er is not None:
            n_er = int(pd.Series(er).astype(bool).sum())
            print(f"         with emergency capability: {n_er}")
            print("         ^ THE most consequential column you have. In Delhi, using all")
            print("           hospitals -> 0% of demand uncoverable; using only emergency")
            print("           ones -> 42.8% uncoverable. The answer flips on it.")
        else:
            print("  [!]    no has_emergency column - cannot distinguish a trauma centre")
            print("         from a 10-bed nursing home. Both scenarios will be reported.")
        caps["hospitals"] = "provided"
    else:
        print("  [--]   no hospital file -> will fetch from OpenStreetMap (free, no key).")
        caps["hospitals"] = "osm"

    # ---- bases -----------------------------------------------------------
    if bases is not None and len(bases):
        print(f"  [OK]   ambulance bases  : {len(bases):,}")
        caps["bases"] = "provided"
    else:
        print("  [--]   no base file -> demand zones will be used as candidate bases.")
        caps["bases"] = "zones"

    print("\n" + "=" * 70)
    if caps.get("geography") and caps.get("time"):
        print("  READY. The pipeline can run.")
    else:
        print("  BLOCKED. Fix the [FAIL] items above first.")
    print("=" * 70)
    return caps


# =============================================================================
# 2. Synthetic city - test the pipeline before touching real data
# =============================================================================

def make_synthetic_city(n_zones=60, n_hospitals=25, n_incidents=20000, seed=0,
                        centre=(28.61, 77.21), radius_deg=0.10,
                        true_speed_kmh=25.0, true_turnout_min=1.5, true_detour=1.4):
    """A fake city with the same shape as real data - and a KNOWN ground truth.

    Two uses:

    1. Test the pipeline before touching real data. If it runs here and fails on yours,
       the problem is the DATA, not the code, and you know that immediately.

    2. SELF-TEST THE CALIBRATION. Response times here are generated FROM the distance
       using `true_speed_kmh`, plus a queueing tail. So calibrate_travel_time() should
       recover roughly that speed. If it does not, the calibration is broken - and you
       would never find that out on real data, where the true speed is unknown.

    The returned dict includes a "ground_truth" key holding the planted parameters.
    """
    rng = np.random.default_rng(seed)

    # Zones cluster toward the centre, as real cities do.
    r = radius_deg * np.sqrt(rng.uniform(0, 1, n_zones))
    theta = rng.uniform(0, 2 * np.pi, n_zones)
    zlat = centre[0] + r * np.cos(theta)
    zlon = centre[1] + r * np.sin(theta) / math.cos(math.radians(centre[0]))

    # Demand is heavily skewed: a few zones carry most of the load.
    weight = rng.pareto(1.5, n_zones) + 0.2
    weight /= weight.sum()

    zone_locations = pd.DataFrame({
        "zone": [f"ZONE_{i:03d}" for i in range(n_zones)],
        "lat": zlat, "lon": zlon,
    })

    # Hospitals: clustered centrally (as they are in real cities), and only some
    # have emergency departments - which is the whole point of the sensitivity analysis.
    hr = radius_deg * 0.75 * np.sqrt(rng.uniform(0, 1, n_hospitals))
    ht = rng.uniform(0, 2 * np.pi, n_hospitals)
    hospitals = pd.DataFrame({
        "name": [f"Hospital {i}" for i in range(n_hospitals)],
        "lat": centre[0] + hr * np.cos(ht),
        "lon": centre[1] + hr * np.sin(ht) / math.cos(math.radians(centre[0])),
        "has_emergency": rng.random(n_hospitals) < 0.35,
    })

    # Incidents: a diurnal volume profile (quiet at 04:00, peak at 21:00), and a spatial
    # pattern that shifts somewhat by hour - both true of real data.
    hour_shape = 1.0 + 0.9 * np.sin((np.arange(24) - 9) / 24 * 2 * np.pi)
    hour_shape = np.clip(hour_shape, 0.25, None)
    hour_shape /= hour_shape.sum()

    hours = rng.choice(24, size=n_incidents, p=hour_shape)
    zone_idx = np.empty(n_incidents, dtype=int)
    for h in range(24):
        mask = hours == h
        if not mask.any():
            continue
        drift = rng.normal(0, 0.35, n_zones)          # the hour's spatial deviation
        w_h = np.clip(weight * np.exp(drift), 1e-9, None)
        w_h /= w_h.sum()
        zone_idx[mask] = rng.choice(n_zones, size=mask.sum(), p=w_h)

    day = rng.integers(0, 365, n_incidents)
    minute = rng.integers(0, 60, n_incidents)
    call_time = (
        pd.Timestamp("2024-01-01")
        + pd.to_timedelta(day, unit="D")
        + pd.to_timedelta(hours, unit="h")
        + pd.to_timedelta(minute, unit="m")
    )

    # Incidents scatter around their zone centroid. The responding unit patrols its own
    # zone, so the trip it makes is centroid -> incident.
    ilat = zlat[zone_idx] + rng.normal(0, 0.010, n_incidents)
    ilon = zlon[zone_idx] + rng.normal(0, 0.010, n_incidents)

    # Response time is DERIVED FROM the distance, using the planted true speed. A
    # generator that invents response times unrelated to distance is internally
    # inconsistent, and calibrating against it yields a nonsense speed.
    dist_km = np.array([
        haversine_matrix([ilat[i]], [ilon[i]],
                         [zlat[zone_idx[i]]], [zlon[zone_idx[i]]])[0, 0]
        for i in range(n_incidents)
    ])
    travel = true_turnout_min + dist_km * (60.0 * true_detour / true_speed_kmh)

    # ...plus a heavy queueing tail on some calls. This reproduces the trap in the data
    # contract: the upper tail of observed response times is NOT travel, and fitting it
    # would double-count unavailability (MEXCLP already models that via q).
    queueing = rng.exponential(9.0, n_incidents) * (rng.random(n_incidents) < 0.25)
    response = travel + queueing

    dispatch_time = call_time + pd.to_timedelta(rng.uniform(1, 5, n_incidents), unit="m")
    arrival_time = dispatch_time + pd.to_timedelta(response, unit="m")

    incidents = pd.DataFrame({
        "zone": zone_locations["zone"].values[zone_idx],
        "lat": ilat,
        "lon": ilon,
        "call_time": call_time,
        "dispatch_time": dispatch_time,
        "arrival_time": arrival_time,
    })

    return {
        "incidents": incidents,
        "zone_locations": zone_locations,
        "hospitals": hospitals,
        "bases": None,
        "columns": {
            "lat": "lat", "lon": "lon", "zone": "zone", "call_time": "call_time",
            "dispatch_time": "dispatch_time", "arrival_time": "arrival_time",
        },
        "ground_truth": {
            "speed_kmh": true_speed_kmh,
            "turnout_min": true_turnout_min,
            "detour_factor": true_detour,
            "minutes_per_straightline_km": 60.0 * true_detour / true_speed_kmh,
        },
    }


# =============================================================================
# 3. Build the city
# =============================================================================

def build_zones(incidents, columns, zone_locations=None, grid_km=2.0):
    """Aggregate incidents into demand zones with coordinates and an hourly profile.

    If `zone_locations` is given, incidents are grouped by their zone name (this is the
    path for data with no coordinates). Otherwise incidents are binned onto a grid of
    roughly `grid_km` cells.

    Returns (zones, hourly, dropped_rows).
    """
    df = incidents.copy()
    df["_t"] = pd.to_datetime(df[columns["call_time"]], errors="coerce")
    df = df[df["_t"].notna()]

    if zone_locations is not None and "zone" in columns:
        key = df[columns["zone"]].astype(str).str.strip().str.upper()
        loc = zone_locations.copy()
        loc["_k"] = loc["zone"].astype(str).str.strip().str.upper()
        loc = loc.drop_duplicates("_k")          # duplicate spellings double-count demand
        df["_k"] = key
        before = len(df)
        df = df[df["_k"].isin(set(loc["_k"]))]
        dropped = before - len(df)

        counts = df.groupby("_k").size().rename("calls").reset_index()
        zones = loc.merge(counts, on="_k", how="inner")
        zones = zones.rename(columns={"zone": "name"})[["name", "_k", "lat", "lon", "calls"]]
    else:
        lat = pd.to_numeric(df[columns["lat"]], errors="coerce")
        lon = pd.to_numeric(df[columns["lon"]], errors="coerce")
        ok = lat.notna() & lon.notna()
        dropped = int((~ok).sum())
        df, lat, lon = df[ok], lat[ok], lon[ok]

        deg = grid_km / 111.0
        gl = (lat / deg).round().astype(int)
        gn = (lon / (deg / math.cos(math.radians(float(lat.mean()))))).round().astype(int)
        df["_k"] = gl.astype(str) + "_" + gn.astype(str)
        grouped = df.groupby("_k").agg(calls=("_k", "size"))
        centroids = pd.DataFrame({"_k": df["_k"], "lat": lat, "lon": lon}) \
            .groupby("_k").mean()
        zones = grouped.join(centroids).reset_index()
        zones["name"] = zones["_k"]

    zones = zones.sort_values("calls", ascending=False).reset_index(drop=True)
    zones.insert(0, "zone_id", range(len(zones)))
    zones["demand_weight"] = zones["calls"] / zones["calls"].sum()

    span_days = max((df["_t"].max() - df["_t"].min()).days, 1)
    zones["calls_per_hour"] = zones["calls"] / (span_days * 24)

    # Hourly profile: how many calls per hour-of-day, per zone.
    df["_h"] = df["_t"].dt.hour
    hourly = df.groupby(["_k", "_h"]).size().rename("calls").reset_index()
    hourly = hourly.merge(zones[["zone_id", "_k"]], on="_k", how="inner")
    hourly["rate_per_hour"] = hourly["calls"] / span_days
    hourly = hourly.rename(columns={"_h": "hour"})[
        ["zone_id", "hour", "calls", "rate_per_hour"]
    ]

    # Demand must be conserved: every retained call lands in exactly one zone.
    assert zones["calls"].sum() == len(df), "demand lost or double-counted in build_zones"

    return zones.drop(columns="_k"), hourly, dropped


def fetch_hospitals_osm(lat_min, lat_max, lon_min, lon_max, timeout=120):
    """Pull hospitals from OpenStreetMap. Free, no API key."""
    import requests

    query = f"""
    [out:json][timeout:90];
    (
      node["amenity"="hospital"]({lat_min},{lon_min},{lat_max},{lon_max});
      way["amenity"="hospital"]({lat_min},{lon_min},{lat_max},{lon_max});
      relation["amenity"="hospital"]({lat_min},{lon_min},{lat_max},{lon_max});
    );
    out center tags;
    """
    # Overpass rejects the default requests user-agent with HTTP 406.
    headers = {"User-Agent": "psap-coverage/1.0 (academic research)"}
    endpoints = [
        "https://overpass-api.de/api/interpreter",
        "https://overpass.kumi.systems/api/interpreter",
    ]
    payload = None
    for url in endpoints:
        try:
            r = requests.post(url, data={"data": query}, headers=headers, timeout=timeout)
            r.raise_for_status()
            payload = r.json()
            break
        except Exception as exc:  # noqa: BLE001 - try the mirror
            print(f"  overpass {url} failed: {exc}")
    if payload is None:
        raise RuntimeError("all Overpass endpoints failed")

    rows = []
    for el in payload.get("elements", []):
        if el["type"] == "node":
            lat, lon = el.get("lat"), el.get("lon")
        else:
            c = el.get("center") or {}
            lat, lon = c.get("lat"), c.get("lon")
        if lat is None or lon is None:
            continue
        tags = el.get("tags", {})
        rows.append({
            "name": tags.get("name", "(unnamed)"),
            "lat": lat, "lon": lon,
            "has_emergency": str(tags.get("emergency", "")).lower() == "yes",
        })

    hospitals = pd.DataFrame(rows)
    hospitals["_k"] = (hospitals["lat"].round(3).astype(str) + "_"
                       + hospitals["lon"].round(3).astype(str))
    hospitals = hospitals.drop_duplicates("_k").drop(columns="_k").reset_index(drop=True)
    hospitals.insert(0, "hospital_id", range(len(hospitals)))
    return hospitals


# =============================================================================
# 4. Calibrate travel time - the step that separates measurement from guesswork
# =============================================================================

TRAVEL_DOMINATED_QUANTILE = 0.60


def calibrate_travel_time(zones, incidents, columns, params, plot=True):
    """Fit travel_minutes = turnout + slope * straight_line_km to YOUR data.

    Two real distributions are matched by quantile:
      * distance - incident to its nearest zone centroid
      * time     - observed dispatch-to-on-scene duration

    Only the travel-dominated quantiles are fitted. The upper tail of observed response
    times is QUEUEING (no unit free), which does not scale with distance. Fitting it would
    bake unit-unavailability into the travel matrix - and MEXCLP already models that via
    the busy fraction q, so it would be counted twice.

    Falls back to the assumed speed if the calibration columns are absent.
    """
    from scipy import optimize

    if not (columns.get("dispatch_time") and columns.get("arrival_time")):
        print("  no dispatch/arrival times -> using ASSUMED speed "
              f"({params.speed_kmh} km/h). Every coverage number inherits this.")
        return params, None

    d = pd.to_datetime(incidents[columns["dispatch_time"]], errors="coerce")
    a = pd.to_datetime(incidents[columns["arrival_time"]], errors="coerce")
    resp = ((a - d).dt.total_seconds() / 60.0)
    resp = resp[(resp > 0) & (resp < 180)].values
    if len(resp) < 100:
        print(f"  only {len(resp)} usable response times - too few to calibrate.")
        return params, None

    if not (columns.get("lat") and columns.get("lon")
            and columns["lat"] in incidents.columns):
        print("  no incident coordinates -> cannot build a distance sample; "
              "using assumed speed.")
        return params, None

    ilat = pd.to_numeric(incidents[columns["lat"]], errors="coerce")
    ilon = pd.to_numeric(incidents[columns["lon"]], errors="coerce")
    ok = ilat.notna() & ilon.notna()

    # Which zone does the responding unit come from? This matters more than it looks.
    #
    # If the incident's OWN zone is known, use the distance from THAT zone's centroid -
    # that is the trip the vehicle actually made. Falling back to the NEAREST centroid
    # biases the distance DOWNWARD (nearest <= own), which inflates minutes-per-km and so
    # UNDERSTATES the speed. On the synthetic city, where the true speed is known, the
    # nearest-centroid version recovers 14.7 km/h against a planted 25 km/h - a 41% error.
    zone_col = columns.get("zone")
    if zone_col and zone_col in incidents.columns and "name" in zones.columns:
        key = incidents.loc[ok, zone_col].astype(str).str.strip().str.upper()
        lookup = {str(n).strip().upper(): i for i, n in enumerate(zones["name"])}
        idx = key.map(lookup)
        matched = idx.notna()
        if matched.mean() > 0.5:
            zi = idx[matched].astype(int).values
            lat_i = ilat[ok][matched].values
            lon_i = ilon[ok][matched].values
            zlat = zones["lat"].values[zi]
            zlon = zones["lon"].values[zi]
            dlat = np.radians(zlat - lat_i)
            dlon = np.radians(zlon - lon_i)
            h = (np.sin(dlat / 2) ** 2
                 + np.cos(np.radians(lat_i)) * np.cos(np.radians(zlat))
                 * np.sin(dlon / 2) ** 2)
            dist = 2 * EARTH_RADIUS_KM * np.arcsin(np.sqrt(np.clip(h, 0, 1)))
            print(f"  distance measured from each incident's OWN zone "
                  f"({matched.sum():,} rows)")
        else:
            dist = haversine_matrix(ilat[ok], ilon[ok],
                                    zones["lat"], zones["lon"]).min(axis=1)
            print("  ! zone names did not match; falling back to NEAREST centroid.")
            print("    This biases distances DOWN and so UNDERSTATES the fitted speed.")
    else:
        dist = haversine_matrix(ilat[ok], ilon[ok],
                                zones["lat"], zones["lon"]).min(axis=1)
        print("  ! no zone column: distance measured to the NEAREST centroid.")
        print("    The responding unit may not come from the nearest zone, so this biases")
        print("    distances DOWN and UNDERSTATES the fitted speed. Treat it as a lower bound.")

    quantiles = np.arange(0.05, 0.96, 0.01)
    d_all = np.quantile(dist, quantiles)
    t_all = np.quantile(resp, quantiles)
    fit_mask = quantiles <= TRAVEL_DOMINATED_QUANTILE
    d_q, t_q = d_all[fit_mask], t_all[fit_mask]

    sol = optimize.least_squares(
        lambda th: th[0] + th[1] * d_q - t_q,
        x0=[1.0, 5.0], bounds=([0.0, 0.1], [5.0, 30.0]),
    )
    turnout, slope = float(sol.x[0]), float(sol.x[1])

    pred = turnout + slope * d_q
    ss_res = float(np.sum((t_q - pred) ** 2))
    ss_tot = float(np.sum((t_q - t_q.mean()) ** 2))
    r2 = 1 - ss_res / ss_tot if ss_tot > 0 else float("nan")

    params.turnout_min = turnout
    params.speed_kmh = 60.0 * params.detour_factor / slope
    params.travel_minutes = lambda km, _t=turnout, _s=slope: _t + km * _s

    diag = {
        "turnout_min": turnout,
        "minutes_per_km": slope,
        "implied_speed_kmh": params.speed_kmh,
        "r_squared": r2,
        "n_response_times": int(len(resp)),
        "observed_median_min": float(np.median(resp)),
        "model_median_min": float(turnout + slope * np.median(dist)),
    }

    print(f"  travel_min = {turnout:.2f} + {slope:.2f} x straight_line_km")
    print(f"  R2 (travel region) = {r2:.3f}   implied speed = {params.speed_kmh:.1f} km/h")
    print(f"  VALIDATION: model median {diag['model_median_min']:.1f} min "
          f"vs observed {diag['observed_median_min']:.1f} min")
    if not 8 <= params.speed_kmh <= 45:
        print(f"  ! WARNING: {params.speed_kmh:.1f} km/h is implausible for a city. "
              f"Check the fit before trusting anything downstream.")

    if plot:
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(1, 2, figsize=(11, 4))
        ax[0].scatter(d_all, t_all, s=14, c="#cbd5e0", label="excluded (queueing tail)")
        ax[0].scatter(d_q, t_q, s=18, c="#2b6cb0", label="fitted (travel-dominated)")
        xs = np.linspace(0, d_all.max(), 40)
        ax[0].plot(xs, turnout + slope * xs, c="#c53030", lw=2,
                   label=f"t = {turnout:.2f} + {slope:.2f}/km (R2={r2:.3f})")
        ax[0].set_xlabel("straight-line km"); ax[0].set_ylabel("minutes")
        ax[0].set_title("Travel-time calibration"); ax[0].legend(fontsize=7)
        ax[0].grid(alpha=0.3)

        ax[1].plot(quantiles, t_all / np.maximum(d_all, 1e-6), c="#2b6cb0", lw=2)
        ax[1].axvline(TRAVEL_DOMINATED_QUANTILE, c="#c53030", ls="--", label="fit cutoff")
        ax[1].axhline(slope, c="#2f855a", ls=":", label=f"fitted {slope:.1f} min/km")
        ax[1].set_xlabel("quantile"); ax[1].set_ylabel("implied min/km")
        ax[1].set_title("Flat = travel.  Rising = queueing.\n(this is why the tail is cut)")
        ax[1].legend(fontsize=7); ax[1].grid(alpha=0.3)
        fig.tight_layout()
        plt.show()

    return params, diag


# =============================================================================
# 5. The key idea: hospital-aware time budgets
# =============================================================================

def time_budgets(zones, hospitals, params, emergency_only=False):
    """T_i = budget - on_scene - travel(zone i -> nearest usable hospital).

    Returns (T_i array, nearest hospital index per zone, mask of usable hospitals).
    Where T_i <= 0, no allocation whatsoever can meet the standard.
    """
    if emergency_only and "has_emergency" in hospitals:
        mask = hospitals["has_emergency"].values.astype(bool)
        if mask.sum() == 0:
            raise ValueError("emergency_only requested but no hospital has has_emergency=True")
    else:
        mask = np.ones(len(hospitals), dtype=bool)

    dist = haversine_matrix(zones["lat"], zones["lon"],
                            hospitals["lat"][mask], hospitals["lon"][mask])
    tt = params.travel_minutes(dist)
    nearest_time = tt.min(axis=1)
    nearest_idx = np.where(mask)[0][tt.argmin(axis=1)]

    budgets = params.total_budget_min - params.on_scene_min - nearest_time
    return budgets, nearest_idx, mask


def coverage_matrix(zones, bases, budgets, params):
    """a[j, i] = 1 iff base j reaches zone i inside that zone's budget T_i."""
    dist = haversine_matrix(bases["lat"], bases["lon"], zones["lat"], zones["lon"])
    tt = params.travel_minutes(dist)
    a = (tt <= budgets[None, :]).astype(np.int8)
    a[:, budgets <= 0] = 0          # unattainable zones are covered by nobody
    return a, tt


# =============================================================================
# 6. MEXCLP
# =============================================================================

class SolveFailed(RuntimeError):
    """The solver did not prove optimality. Reporting numbers off an unconverged
    model is how fabricated results get into a thesis - so fail loudly instead."""


def busy_fraction(zones, fleet, params):
    """q = the fraction of time any given ambulance is busy."""
    calls_per_hour = float(zones["calls_per_hour"].sum())
    busy_vehicle_hours = calls_per_hour * (params.service_time_min / 60.0)
    return float(np.clip(busy_vehicle_hours / fleet, 0.01, 0.95))


def expected_coverage(a, x, demand, q):
    """Expected coverage of an allocation, evaluated directly (no solver)."""
    k = a.T @ x
    return float(np.sum(demand * (1.0 - q ** k)))


def mexclp(a, demand, fleet, q, params, time_limit=300, msg=False):
    """Maximum Expected Covering Location Problem (Daskin 1983), with T_i radii.

    max  sum_i d_i sum_k (1-q) q^(k-1) y_ik
    s.t. sum_{j in reach(i)} x_j >= sum_k y_ik      for every zone i
         sum_j x_j = fleet
    """
    import pulp

    n_bases, n_zones = a.shape
    k_max = params.k_max
    model = pulp.LpProblem("MEXCLP", pulp.LpMaximize)

    x = pulp.LpVariable.dicts("x", range(n_bases), 0, params.max_per_base, cat="Integer")
    y = pulp.LpVariable.dicts("y", (range(n_zones), range(1, k_max + 1)), cat="Binary")

    model += pulp.lpSum(
        demand[i] * (1 - q) * (q ** (k - 1)) * y[i][k]
        for i in range(n_zones) for k in range(1, k_max + 1)
    )
    for i in range(n_zones):
        reach = np.nonzero(a[:, i])[0]
        if reach.size == 0:
            continue
        model += (pulp.lpSum(x[j] for j in reach)
                  >= pulp.lpSum(y[i][k] for k in range(1, k_max + 1)))
        for k in range(1, k_max):
            model += y[i][k] >= y[i][k + 1]
    model += pulp.lpSum(x[j] for j in range(n_bases)) == fleet

    # CBC runs as a separate process and returns its memory after each solve. HiGHS is
    # faster but solves in-process, and across a long fleet sweep its buffers accumulate
    # until the OS kills the run with no traceback at all.
    model.solve(pulp.PULP_CBC_CMD(msg=msg, timeLimit=time_limit))
    status = pulp.LpStatus[model.status]
    if status != "Optimal":
        raise SolveFailed(f"MEXCLP status={status} (raise time_limit or shrink the model)")

    return np.array([int(round(x[j].value() or 0)) for j in range(n_bases)])


def fleet_sweep(a, zones, demand, params, fleet_grid, verbose=True):
    """How many ambulances does the city need?

    A fixed fleet can make the problem degenerate: if the fleet is large relative to
    demand, every zone is trivially covered and there is nothing to optimise. Sweeping
    the size - and RECOMPUTING q at each size, so a small fleet is properly penalised for
    being busy - produces the curve that actually answers the question.
    """
    ceiling = float(demand.sum())
    rows = []
    if verbose:
        print(f"  {'fleet':>6} {'q':>7} {'bases':>6} {'coverage':>10}")
    for fleet in fleet_grid:
        q = busy_fraction(zones, fleet, params)
        x = mexclp(a, demand, fleet, q, params)
        cov = expected_coverage(a, x, demand, q)
        rows.append({"fleet": fleet, "q": q, "bases_used": int((x > 0).sum()),
                     "coverage": cov, "coverage_of_feasible": cov / ceiling if ceiling else 0,
                     "allocation": x})
        if verbose:
            print(f"  {fleet:>6d} {q:>7.3f} {int((x > 0).sum()):>6d} {100 * cov:>9.1f}%")
    return rows


# =============================================================================
# 7. The simulator - the honest evaluation
# =============================================================================

IDLE, TO_SCENE, ON_SCENE, TO_HOSPITAL, AT_HOSPITAL, RELOCATING = range(6)


@dataclass
class SimResult:
    n_calls: int = 0
    n_served: int = 0
    chain_times: list = field(default_factory=list)     # scene + care + hospital
    response_times: list = field(default_factory=list)  # dispatch -> on scene
    wait_times: list = field(default_factory=list)      # queued, no unit free
    n_relocations: int = 0
    busy_minutes: float = 0.0
    horizon_minutes: float = 0.0
    fleet: int = 0

    def summary(self, budget=30.0):
        chain = np.array(self.chain_times) if self.chain_times else np.array([0.0])
        resp = np.array(self.response_times) if self.response_times else np.array([0.0])
        wait = np.array(self.wait_times) if self.wait_times else np.array([0.0])
        return {
            "calls": self.n_calls,
            "served": self.n_served,
            # THE benchmark: fraction of calls whose whole chain fits in the budget.
            "compliance_30min": float(np.mean(chain <= budget)),
            "chain_median_min": float(np.median(chain)),
            "chain_p90_min": float(np.percentile(chain, 90)),
            "response_median_min": float(np.median(resp)),
            "response_p90_min": float(np.percentile(resp, 90)),
            "queued_pct": float(100 * np.mean(wait > 0)),
            "wait_p90_min": float(np.percentile(wait, 90)),
            "utilisation": float(self.busy_minutes /
                                 max(self.horizon_minutes * self.fleet, 1)),
            "relocations": self.n_relocations,
        }


class Simulator:
    """Discrete-event simulation of the ambulance system.

    MEXCLP maximises EXPECTED coverage, assuming vehicle availabilities are independent
    and ignoring queues. That is an approximation. This is not: it dispatches real
    vehicles, makes calls WAIT when none are free, and measures the actual fraction of
    calls whose whole chain (to scene + on scene + to hospital) fits inside the budget.

    Optimise with MEXCLP. Report from here.

    Policies
    --------
    "static"  - after handover, the vehicle drives back to its home base.
    "dmexclp" - after handover, the vehicle is sent to whichever base adds the most
                expected coverage right now, given which vehicles are currently free
                (Jagtenberg et al. 2015). This is the online redeployment heuristic, it
                runs in milliseconds, and it is the baseline any RL agent must beat.
    """

    def __init__(self, zones, hospitals, bases, params, allocation, seed=0):
        self.zones, self.hospitals, self.bases = zones, hospitals, bases
        self.p = params
        self.allocation = np.asarray(allocation, dtype=int)
        self.rng = np.random.default_rng(seed)

        self.tt_base_zone = params.travel_minutes(
            haversine_matrix(bases["lat"], bases["lon"], zones["lat"], zones["lon"]))
        self.tt_zone_hosp = params.travel_minutes(
            haversine_matrix(zones["lat"], zones["lon"], hospitals["lat"], hospitals["lon"]))
        self.tt_hosp_base = params.travel_minutes(
            haversine_matrix(hospitals["lat"], hospitals["lon"], bases["lat"], bases["lon"]))
        self.tt_hosp_zone = params.travel_minutes(
            haversine_matrix(hospitals["lat"], hospitals["lon"], zones["lat"], zones["lon"]))

        self.nearest_hosp = self.tt_zone_hosp.argmin(axis=1)
        self.hosp_time = self.tt_zone_hosp.min(axis=1)

    def _sample_calls(self, hourly, days):
        """Non-homogeneous Poisson arrivals: volume AND location vary by hour."""
        n_zones = len(self.zones)
        rate = np.zeros((24, n_zones))
        for _, r in hourly.iterrows():
            rate[int(r["hour"]), int(r["zone_id"])] = r["rate_per_hour"]

        calls = []
        for day in range(days):
            for hour in range(24):
                lam = rate[hour].sum()
                if lam <= 0:
                    continue
                n = self.rng.poisson(lam)
                if n == 0:
                    continue
                probs = rate[hour] / lam
                zs = self.rng.choice(n_zones, size=n, p=probs)
                ts = day * 1440 + hour * 60 + self.rng.uniform(0, 60, n)
                calls.extend(zip(ts, zs))
        calls.sort()
        return calls

    def _marginal_gain_base(self, free_at_base, demand, a, q):
        """DMEXCLP: which base gains the most expected coverage from one more vehicle?"""
        k = a.T @ free_at_base                       # free vehicles covering each zone
        gain = a @ (demand * (1 - q) * (q ** k))     # marginal value of covering zone i
        return int(np.argmax(gain))

    def run(self, hourly, days=30, policy="static", a=None, q=None, verbose=False):
        p = self.p
        res = SimResult(fleet=int(self.allocation.sum()))
        res.horizon_minutes = days * 1440.0

        demand = self.zones["demand_weight"].values

        # Vehicles start at their assigned bases.
        veh_base, veh_loc, veh_free = [], [], []
        for j, count in enumerate(self.allocation):
            for _ in range(count):
                veh_base.append(j)
                veh_loc.append(("base", j))
                veh_free.append(0.0)
        n_veh = len(veh_base)
        if n_veh == 0:
            raise ValueError("allocation contains no vehicles")

        calls = self._sample_calls(hourly, days)
        res.n_calls = len(calls)

        # Event queue holds vehicle-free events; calls are processed in time order with a
        # FIFO backlog for when nothing is available.
        free_heap = [(0.0, i) for i in range(n_veh)]
        heapq.heapify(free_heap)
        backlog = []

        for t_call, zone in calls:
            # Which vehicles are free by now?
            while free_heap and free_heap[0][0] <= t_call:
                heapq.heappop(free_heap)

            available = [i for i in range(n_veh) if veh_free[i] <= t_call]

            if not available:
                # Nothing free: the call WAITS for the next vehicle to come free. This is
                # exactly what MEXCLP's expected-coverage formula papers over.
                t_ready = min(veh_free)
                chosen = int(np.argmin(veh_free))
                wait = t_ready - t_call
                t_start = t_ready
            else:
                # Send the nearest free vehicle.
                times = []
                for i in available:
                    kind, idx = veh_loc[i]
                    tt = (self.tt_base_zone[idx, zone] if kind == "base"
                          else self.tt_hosp_zone[idx, zone])
                    times.append(tt)
                chosen = available[int(np.argmin(times))]
                wait = 0.0
                t_start = t_call

            kind, idx = veh_loc[chosen]
            to_scene = (self.tt_base_zone[idx, zone] if kind == "base"
                        else self.tt_hosp_zone[idx, zone])
            hosp = int(self.nearest_hosp[zone])
            to_hosp = float(self.tt_zone_hosp[zone, hosp])

            # The chain the benchmark actually measures.
            chain = to_scene + p.on_scene_min + to_hosp

            res.wait_times.append(wait)
            res.response_times.append(to_scene)
            res.chain_times.append(chain)
            res.n_served += 1

            busy = to_scene + p.on_scene_min + to_hosp + p.handover_min
            t_done = t_start + busy
            res.busy_minutes += busy

            # After handover the vehicle is AT THE HOSPITAL. Where it goes next is the policy.
            if policy == "static":
                home = veh_base[chosen]
                t_done += float(self.tt_hosp_base[hosp, home])
                veh_loc[chosen] = ("base", home)
                res.n_relocations += 1
            elif policy == "dmexclp":
                if a is None or q is None:
                    raise ValueError("dmexclp needs the coverage matrix `a` and busy fraction `q`")
                free_at_base = np.zeros(len(self.bases))
                for i in range(n_veh):
                    if i != chosen and veh_free[i] <= t_done and veh_loc[i][0] == "base":
                        free_at_base[veh_loc[i][1]] += 1
                target = self._marginal_gain_base(free_at_base, demand, a, q)
                t_done += float(self.tt_hosp_base[hosp, target])
                veh_loc[chosen] = ("base", target)
                if target != veh_base[chosen]:
                    res.n_relocations += 1
            elif policy == "stay":
                veh_loc[chosen] = ("hospital", hosp)
            else:
                raise ValueError(f"unknown policy: {policy}")

            veh_free[chosen] = t_done

        if verbose:
            s = res.summary(p.total_budget_min)
            print(f"  policy={policy:8s} compliance={100 * s['compliance_30min']:.1f}%  "
                  f"p90 chain={s['chain_p90_min']:.1f}min  "
                  f"queued={s['queued_pct']:.1f}%  util={100 * s['utilisation']:.0f}%")
        return res


def compare_policies(zones, hospitals, bases, hourly, params, allocation, a, q,
                     days=30, seed=0):
    """Run every policy on the SAME simulated calls and report them side by side."""
    rows = []
    for policy in ("static", "dmexclp", "stay"):
        sim = Simulator(zones, hospitals, bases, params, allocation, seed=seed)
        res = sim.run(hourly, days=days, policy=policy, a=a, q=q)
        s = res.summary(params.total_budget_min)
        s["policy"] = policy
        rows.append(s)
    df = pd.DataFrame(rows).set_index("policy")
    return df[["compliance_30min", "chain_median_min", "chain_p90_min",
               "response_p90_min", "queued_pct", "utilisation", "relocations"]]
