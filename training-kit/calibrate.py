"""
Turn the raw dispatch log into calibrated parameters for the coverage optimizer.

    python calibrate.py jan2019.xlsx

Writes build/calibration.json — aggregate numbers only, no rows, safe to share. That
file is what replaces four assumptions in the optimizer with measurements:

    fleet size      150 invented ambulances      ->  the real call-signs in your log
    fleet location  guessed onto police stations ->  where each unit actually works
    road speed      14.6 km/h (a biased LOWER    ->  fitted on real travel times with
                    BOUND, from a crash-distance     queueing already separated out
                    proxy I could not verify)
    busy fraction   q = 0.115 (assumed)          ->  the measured wait for a free unit

THE TRICK THAT MAKES THE SPEED FIT POSSIBLE
-------------------------------------------
The log records how long a unit took to arrive, but not where it started from — so
there is no distance to fit the time against.

We can recover it. A patrol vehicle works a beat: the station it is dispatched to most
often is, in effect, its home. So for each call-sign we take its MODAL station as its
base, and the distance for a dispatch becomes base -> incident station. Now every row
with an arrival time is a (distance, time) pair, and the speed falls out.

This is also strictly better than the method currently in the optimizer, which measured
each crash's distance to its NEAREST station. The responding unit does not necessarily
come from the nearest station, so that distance was systematically too short, which
inflated minutes-per-km and understated the speed. Attributing each incident to the unit
that ACTUALLY served it removes that bias at the source.

Intra-station trips (distance ~ 0) are a bonus: they measure turnout time directly.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

OUT = Path(__file__).resolve().parent / "build"
OUT.mkdir(exist_ok=True)
PSLL = Path(__file__).resolve().parent / ".." / "text-analyzer" / "Data" / "PSLL.xlsx"

DETOUR = 1.4          # road distance / straight-line distance
ON_SCENE_MIN = 10.0   # assumption, stated (the log does not record it)
TOTAL_BUDGET = 30.0


def norm(c) -> str:
    return re.sub(r"\s+", " ", str(c)).strip()


def upper(s: pd.Series) -> pd.Series:
    return s.astype(str).str.strip().str.upper()


def haversine(lat1, lon1, lat2, lon2):
    R = 6371.0
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dp, dl = np.radians(lat2 - lat1), np.radians(lon2 - lon1)
    a = np.sin(dp / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    return 2 * R * np.arcsin(np.sqrt(a))


def parse_time(s: pd.Series) -> pd.Series:
    return pd.to_datetime(s, errors="coerce", format="mixed", dayfirst=True)


def load_stations() -> pd.DataFrame:
    if not PSLL.exists():
        sys.exit(f"Station coordinates not found at {PSLL.resolve()}")
    p = pd.read_excel(PSLL)
    p.columns = [norm(c) for c in p.columns]
    name = next(c for c in p.columns if "station" in c.lower() or "name" in c.lower())
    lat = next(c for c in p.columns if c.lower().startswith("lat"))
    lon = next(c for c in p.columns if c.lower().startswith("lon"))
    st = p[[name, lat, lon]].copy()
    st.columns = ["station", "lat", "lon"]
    st["station"] = upper(st["station"])
    # PSLL lists at least one station twice under different spellings; keep one.
    return st.groupby("station", as_index=False).agg({"lat": "mean", "lon": "mean"})


def find_station_column(d: pd.DataFrame, known: set[str]) -> str:
    """Find the station column by its VALUES, not its label.

    In this file the station names sit under a header that says 'LP Difference (Min.)'.
    Trusting labels would miss them entirely, so we ask a different question: which
    column's values actually look like the station names we have coordinates for?
    """
    best, best_hits = None, 0
    for c in d.columns:
        vals = set(upper(d[c].dropna()))
        hits = len(vals & known)
        if hits > best_hits:
            best, best_hits = c, hits
    if best is None or best_hits < 20:
        sys.exit("No column matches the known station names — cannot geolocate.")
    print(f"  station column found by content : {best!r}")
    print(f"    ({best_hits} of its values are known stations — the label is irrelevant)")
    return best


def col_like(d: pd.DataFrame, *words):
    for c in d.columns:
        n = norm(c).lower()
        if all(w.lower() in n for w in words):
            return c
    return None


def fit_speed(km: np.ndarray, mins: np.ndarray) -> dict:
    """travel_minutes = turnout + slope * km, on the travel-dominated quantiles only.

    The upper tail of arrival times is not travel — it is a unit that was delayed for
    reasons distance cannot explain. Fitting the whole distribution would bake that into
    the travel matrix, and the optimizer ALREADY models unavailability through q, so the
    delay would be counted twice. We fit below the 60th percentile of time, where
    minutes-per-km is flat.
    """
    keep = (km >= 0) & (mins > 0) & (mins < 120)
    km, mins = km[keep], mins[keep]
    cut = np.quantile(mins, 0.60)
    m = mins <= cut
    x, y = km[m], mins[m]
    if len(x) < 50:
        return {"error": f"only {len(x)} usable travel rows"}

    # A speed can only be fitted if the distances actually VARY. Patrol units are bound
    # to a station's beat, so a unit's base and its incident's station are usually the
    # same place — distance collapses to ~0 and there is nothing to regress against.
    # Without this guard the regression returns a ~0 slope, which inverts to an absurd
    # speed (30,000 km/h) and an R2 of 0. Refuse, rather than report it.
    zero_frac = float((x < 0.5).mean())
    if zero_frac > 0.80 or float(x.std()) < 1.0:
        return {
            "error": "distances do not vary - cannot fit a speed",
            "why": ("the responding unit is based at the same station as the incident in "
                    f"{zero_frac:.0%} of rows, so base->incident distance is ~0. The log "
                    "records a station (a jurisdiction), not the incident's coordinates."),
            "n_rows_available": int(len(km)),
            "distance_km_median": round(float(np.median(x)), 3),
            "distance_km_std": round(float(x.std()), 3),
            "same_station_fraction": round(zero_frac, 3),
            "observed_travel_median_min": round(float(np.median(mins)), 2),
            "observed_travel_p90_min": round(float(np.quantile(mins, 0.9)), 2),
            "fix": ("geocode the incident_addr column (~11k rows carry a street address) "
                    "to get real incident coordinates, OR use only cross-station "
                    "dispatches, where the unit did travel a measurable distance."),
        }

    A = np.vstack([np.ones_like(x), x]).T
    (turnout, slope), *_ = np.linalg.lstsq(A, y, rcond=None)
    pred = turnout + slope * x
    ss_res = float(((y - pred) ** 2).sum())
    ss_tot = float(((y - y.mean()) ** 2).sum())
    r2 = 1 - ss_res / ss_tot if ss_tot else 0.0
    speed = (60.0 / slope) * DETOUR if slope > 0 else float("nan")

    # Even with varying distances, a fit that explains nothing is not a measurement.
    if r2 < 0.05 or not (3.0 < speed < 80.0):
        return {"error": "the fit is not credible - refusing to report a speed",
                "why": ("travel time does not track distance in this data, so no speed "
                        "can be inferred from it"),
                "r_squared": round(float(r2), 4),
                "implied_speed_kmh": round(float(speed), 1),
                "implied_turnout_min": round(float(turnout), 2),
                "n_rows_fitted": int(len(x)),
                "n_rows_available": int(len(km)),
                "distance_km_median": round(float(np.median(x)), 2),
                "distance_km_p90": round(float(np.quantile(x, 0.9)), 2),
                "distance_km_std": round(float(x.std()), 2),
                "same_station_fraction": round(zero_frac, 3),
                "observed_travel_median_min": round(float(np.median(mins)), 2),
                "observed_travel_p90_min": round(float(np.quantile(mins, 0.9)), 2),
                "corr_distance_vs_time": round(float(np.corrcoef(x, y)[0, 1]), 4)}

    return {
        "n_rows_fitted": int(len(x)),
        "n_rows_available": int(len(km)),
        "fitted_up_to_quantile": 0.60,
        "turnout_min": round(float(turnout), 3),
        "minutes_per_straightline_km": round(float(slope), 4),
        "detour_factor": DETOUR,
        "effective_speed_kmh": round(float(speed), 2),
        "r_squared": round(float(r2), 4),
        "observed_median_min": round(float(np.median(mins)), 2),
        "observed_p90_min": round(float(np.quantile(mins, 0.9)), 2),
    }


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit("usage: python calibrate.py jan2019.xlsx")

    d = pd.read_excel(Path(sys.argv[1]), sheet_name=0)
    d.columns = [norm(c) for c in d.columns]
    st = load_stations()
    known = set(st.station)

    print("=" * 70)
    print("CALIBRATING THE OPTIMIZER ON REAL DISPATCH DATA")
    print("=" * 70)
    print(f"  dispatch rows : {len(d):,}")
    print(f"  stations with coordinates : {len(st)}")

    scol = find_station_column(d, known)
    sign = col_like(d, "call-sign") or col_like(d, "mpv no")
    a = col_like(d, "received") or col_like(d, "pa-100")
    b = col_like(d, "dispatched")
    c = col_like(d, "reach")
    if not all([sign, a, b]):
        sys.exit("Missing call-sign / received / dispatched columns.")

    d["_station"] = upper(d[scol])
    d["_unit"] = upper(d[sign])
    d = d[d["_station"].isin(known) & (d["_unit"] != "") & (d["_unit"] != "NAN")]
    print(f"  rows with a known station + a unit : {len(d):,} "
          f"({len(d)/138597:.0%} of the file)")

    # ---------------------------------------------------------------- 1. fleet
    print("\n" + "-" * 70)
    print("1. THE REAL FLEET")
    print("-" * 70)
    home = (d.groupby(["_unit", "_station"]).size()
            .rename("n").reset_index()
            .sort_values("n", ascending=False)
            .drop_duplicates("_unit"))          # each unit's modal station = its base
    per_station = home.groupby("_station").size()
    fleet = {
        "n_units": int(d["_unit"].nunique()),
        "n_bases": int(per_station.size),
        "units_per_base": {k: int(v) for k, v in per_station.items()},
        "calls_per_unit_median": float(d.groupby("_unit").size().median()),
    }
    print(f"  {fleet['n_units']} units across {fleet['n_bases']} bases")
    print(f"  median unit handled {fleet['calls_per_unit_median']:.0f} calls")

    # ---------------------------------------------------------------- 2. queueing
    print("\n" + "-" * 70)
    print("2. QUEUEING — measured, not assumed")
    print("-" * 70)
    q = (parse_time(d[b]) - parse_time(d[a])).dt.total_seconds() / 60
    q = q[(q >= 0) & (q < 24 * 60)]
    queue = {
        "n_rows": int(len(q)),
        "median_min": round(float(q.median()), 2),
        "p75_min": round(float(q.quantile(.75)), 2),
        "p90_min": round(float(q.quantile(.90)), 2),
        "p95_min": round(float(q.quantile(.95)), 2),
        "mean_min": round(float(q.mean()), 2),
    }
    print(f"  delay from call received (A) to unit dispatched (B):")
    print(f"    median {queue['median_min']} min · p90 {queue['p90_min']} min  "
          f"(n={queue['n_rows']:,})")

    # ---- THE DECISIVE TEST -------------------------------------------------
    # What IS this delay? Two explanations, opposite consequences:
    #
    #   QUEUEING for a vehicle  -> it must SPIKE when demand spikes. Congestion
    #                              tracks load, so the 10.9x swing between 04:00 and
    #                              22:00 must show up in the delay. Fix = more/better
    #                              placed vehicles (the optimizer).
    #
    #   CALL PROCESSING by a    -> it stays FLAT all day. A human takes the same time
    #   human operator             to take a call at 4am as at 10pm. Fix = automate the
    #                              call-taking (the Call Agent).
    #
    # Correlating the hourly delay against the hourly call volume separates them.
    hr = parse_time(d[a]).dt.hour
    ok = q.index
    byhour = pd.DataFrame({"hour": hr.loc[ok], "wait": q}).dropna()
    med = byhour.groupby("hour")["wait"].median()
    vol = byhour.groupby("hour").size()
    common = med.index.intersection(vol.index)
    r = float(np.corrcoef(vol.loc[common], med.loc[common])[0, 1])

    print(f"\n  IS IT QUEUEING, OR IS IT CALL-PROCESSING TIME?")
    print(f"    {'hour':>5} {'calls':>8} {'median delay':>14}")
    for h in sorted(common):
        bar = "#" * int(med.loc[h] * 2)
        print(f"    {h:>5} {int(vol.loc[h]):>8,} {med.loc[h]:>12.1f}m  {bar}")
    print(f"\n    busiest hour delay : {med.loc[vol.idxmax()]:.1f} min "
          f"({int(vol.max()):,} calls)")
    print(f"    quietest hour delay: {med.loc[vol.idxmin()]:.1f} min "
          f"({int(vol.min()):,} calls)")
    print(f"    correlation(call volume, delay) = {r:+.3f}")
    print()
    if r > 0.5:
        print("    -> STRONGLY correlated. The delay IS queueing: when more calls")
        print("       arrive, they wait longer. The fix is vehicle capacity and")
        print("       placement — i.e. the optimizer.")
    elif r < 0.2:
        print("    -> NOT correlated with load. This is NOT queueing for a vehicle;")
        print("       it is the fixed cost of a HUMAN processing the call. It does")
        print("       not shrink when the city is quiet. The fix is to automate the")
        print("       call-taking — which is exactly what the Call Agent does.")
    else:
        print("    -> Weakly correlated. Both effects are probably present.")

    queue["by_hour_median_min"] = {int(h): round(float(med.loc[h]), 2) for h in common}
    queue["by_hour_calls"] = {int(h): int(vol.loc[h]) for h in common}
    queue["corr_volume_vs_delay"] = round(r, 4)

    # ---------------------------------------------------------------- 3. travel/speed
    print("\n" + "-" * 70)
    print("3. TRAVEL TIME AND ROAD SPEED — from the unit that actually responded")
    print("-" * 70)
    speed = {"error": "no arrival-time column"}
    if c:
        t = (parse_time(d[c]) - parse_time(d[b])).dt.total_seconds() / 60
        base = home.set_index("_unit")["_station"]
        coords = st.set_index("station")
        d["_home"] = d["_unit"].map(base)
        ok = d["_home"].notna() & t.notna()
        sub = d[ok].copy()
        tt = t[ok]
        km = haversine(coords.loc[sub["_home"], "lat"].to_numpy(),
                       coords.loc[sub["_home"], "lon"].to_numpy(),
                       coords.loc[sub["_station"], "lat"].to_numpy(),
                       coords.loc[sub["_station"], "lon"].to_numpy())
        tt_np = tt.to_numpy()
        speed = fit_speed(km, tt_np)

        if "error" in speed:
            print(f"  CANNOT FIT A SPEED: {speed['error']}")
            for k in ("why", "fix"):
                if k in speed:
                    print(f"    {k}: {speed[k]}")
            print(f"    rows with an arrival time : {speed.get('n_rows_available', '?'):,}")
            print(f"    distance  median {speed.get('distance_km_median','?')} km "
                  f"· p90 {speed.get('distance_km_p90','?')} km "
                  f"· same-station {speed.get('same_station_fraction','?')}")
            print(f"    travel    median {speed.get('observed_travel_median_min','?')} min "
                  f"· p90 {speed.get('observed_travel_p90_min','?')} min")
            print(f"    correlation(distance, time) = "
                  f"{speed.get('corr_distance_vs_time','?')}   <- if ~0, distance simply")
            print(f"      does not predict arrival time here, and no speed exists to find.")

            # The units that DID leave their own beat are the only ones with a real
            # distance. If there are enough of them, they can still yield a speed.
            cross = km >= 1.0
            print(f"\n  cross-station dispatches (the unit left its own beat): "
                  f"{int(cross.sum()):,} of {len(km):,}")
            if cross.sum() >= 100:
                alt = fit_speed(km[cross], tt_np[cross])
                speed["cross_station_fit"] = alt
                if "error" not in alt:
                    print(f"    -> fitted on those {alt['n_rows_fitted']:,} rows:")
                    print(f"       travel_min = {alt['turnout_min']} + "
                          f"{alt['minutes_per_straightline_km']} x km  "
                          f"(R2 = {alt['r_squared']})")
                    print(f"       => road speed {alt['effective_speed_kmh']} km/h")
                else:
                    print(f"    -> still not fittable: {alt['error']}")
            else:
                print("    too few to fit — units essentially never leave their station.")
        else:
            intra = (km < 0.5)
            speed["intra_station_trips"] = int(intra.sum())
            if intra.sum() > 20:
                speed["turnout_from_intra_station_min"] = round(
                    float(np.median(tt_np[intra])), 2)
            print(f"  fitted on {speed['n_rows_fitted']:,} real travel times")
            print(f"  travel_min = {speed['turnout_min']} + "
                  f"{speed['minutes_per_straightline_km']} x km   (R2 = {speed['r_squared']})")
            print(f"  => effective road speed: {speed['effective_speed_kmh']} km/h")

    # ---------------------------------------------------------------- 4. demand
    print("\n" + "-" * 70)
    print("4. DEMAND MAP")
    print("-" * 70)
    calls = d.groupby("_station").size()
    ta = parse_time(d[a])
    hourly = ta.dt.hour.value_counts().sort_index()
    demand = {
        "calls_per_station": {k: int(v) for k, v in calls.items()},
        "calls_by_hour": {int(k): int(v) for k, v in hourly.items()},
        "n_stations_with_demand": int(calls.size),
    }
    print(f"  {calls.size} stations carry demand; "
          f"busiest has {int(calls.max()):,} calls, median {int(calls.median()):,}")

    out = {
        "source_rows": int(len(d)),
        "station_column_used": str(scol),
        "fleet": fleet,
        "queueing": queue,
        "travel": speed,
        "demand": demand,
        "assumptions": {"on_scene_min": ON_SCENE_MIN, "total_budget_min": TOTAL_BUDGET,
                        "detour_factor": DETOUR},
        "note": "Police MPV dispatch data, not ambulances. The fleet, queueing and "
                "speed here are REAL; applying them to ambulance planning is a stated "
                "assumption.",
    }
    (OUT / "calibration.json").write_text(json.dumps(out, indent=2), encoding="utf-8")

    print("\n" + "=" * 70)
    print(f"wrote {OUT / 'calibration.json'}")
    print("Aggregates only - no rows, no names, no addresses. Safe to share.")
    print("=" * 70)


if __name__ == "__main__":
    main()
