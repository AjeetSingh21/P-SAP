"""
Step 1 - Build the demand model.

Turns the 2018 Delhi dispatch log into the two things every ambulance location
model needs:

  1. demand ZONES with coordinates          -> build/zones.csv
  2. how demand VARIES BY HOUR in each zone -> build/demand_hourly.csv

Method
------
The dispatch log (139,685 rows) has a call timestamp on every row but no
coordinates. The police-station file (PSLL.xlsx) has coordinates for 175
stations. Joining them on the station name georeferences 66,974 of the calls,
covering 174 of the 175 stations. The remaining rows carry a numeric code
instead of a station name and cannot be recovered - they are dropped, and the
drop is reported rather than hidden.

Each police station therefore becomes one demand zone, located at the station's
coordinates and weighted by the calls attributed to it. This is standard
practice: demand is aggregated to a set of discrete nodes, and the node is the
finest spatial resolution the data actually supports.

Run:  python coverage-optimizer/step1_build_demand.py
"""
import json
import re

import numpy as np
import pandas as pd

import config as C
import provenance as P


def normalise_name(value):
    """Upper-case, strip punctuation, collapse whitespace - so 'DELHI CANTT.'
    and 'delhi  cantt' become the same key."""
    if pd.isna(value):
        return None
    text = str(value).upper().strip().replace(".", " ").replace("-", " ")
    text = re.sub(r"[^A-Z0-9 ]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text or None


def load_stations():
    stations = pd.read_excel(C.STATIONS_XLSX)
    stations = stations.rename(
        columns={
            "Police Station Name ": "station_name",
            "Incidents Number": "psll_incidents",
            "Latitude": "lat",
            "Longitude": "lon",
        }
    )
    stations["key"] = stations["station_name"].map(normalise_name)

    bbox = C.DELHI_BBOX
    inside = (
        stations["lat"].between(bbox["lat_min"], bbox["lat_max"])
        & stations["lon"].between(bbox["lon_min"], bbox["lon_max"])
    )
    if not inside.all():
        print(f"  ! dropped {(~inside).sum()} station(s) outside the Delhi bounding box")
    stations = stations.loc[inside]

    # PSLL lists a few stations twice under different spellings (e.g. "K.N. KATJU
    # MARG" and "K.N.KATJU MARG", same coordinates, incident count split between
    # them). Collapse them, or the demand join double-counts those calls.
    duplicates = stations["key"].duplicated().sum()
    if duplicates:
        print(f"  ! merged {duplicates} duplicate station spelling(s)")
        stations = (
            stations.groupby("key", as_index=False)
            .agg(
                station_name=("station_name", "first"),
                psll_incidents=("psll_incidents", "sum"),
                lat=("lat", "first"),
                lon=("lon", "first"),
            )
        )
    return stations.reset_index(drop=True)


def load_dispatch():
    raw = pd.read_excel(C.DISPATCH_XLSX)
    calls = pd.DataFrame(
        {
            "station": raw["Police\nStation"],
            "call_time": pd.to_datetime(
                raw["Call Received at PA-100\n(A)"], errors="coerce"
            ),
            "nature": raw["Nature of Call"],
            "callsign": raw["Call Passed to MPV No.\n(Call-Sign)"],
            "response_min": pd.to_numeric(
                raw["MPV Differen-ce\n(Min.)\n(C-B)"], errors="coerce"
            ),
        }
    )
    calls["key"] = calls["station"].map(normalise_name)
    return calls


def main():
    print("Step 1 - building the demand model\n")

    stations = load_stations()
    print(f"  stations with coordinates : {len(stations)}")

    calls = load_dispatch()
    print(f"  dispatch records          : {len(calls):,}")

    known = set(stations["key"])
    matched = calls["key"].isin(known)
    geo = calls.loc[matched & calls["call_time"].notna()].copy()

    print(
        f"  georeferenced by station  : {len(geo):,} "
        f"({100 * len(geo) / len(calls):.1f}% of the log)"
    )
    print(
        f"  dropped (numeric code, no station name): "
        f"{len(calls) - matched.sum():,}"
    )

    # ---------------------------------------------------------------- zones
    per_zone = (
        geo.groupby("key").size().rename("calls_2018").reset_index()
    )
    zones = stations.merge(per_zone, on="key", how="left")
    zones["calls_2018"] = zones["calls_2018"].fillna(0).astype(int)

    # demand_weight is the share of city-wide demand arising in this zone. Every
    # coverage objective is a demand-weighted sum, so this is the weight d_i.
    total = zones["calls_2018"].sum()
    zones["demand_weight"] = zones["calls_2018"] / total
    zones["calls_per_hour"] = zones["calls_2018"] / (365 * 24)
    zones = zones.sort_values("calls_2018", ascending=False).reset_index(drop=True)
    zones.insert(0, "zone_id", range(len(zones)))

    zones_out = zones[
        [
            "zone_id",
            "station_name",
            "key",
            "lat",
            "lon",
            "calls_2018",
            "demand_weight",
            "calls_per_hour",
            "psll_incidents",
        ]
    ]
    # The zone demands must account for every georeferenced call exactly once.
    assert total == len(geo), f"demand lost or double-counted: {total} != {len(geo)}"

    zones_out.to_csv(C.BUILD / "zones.csv", index=False)

    print(f"\n  zones written             : {len(zones_out)}  -> build/zones.csv")
    print(f"  total georeferenced calls : {total:,}")
    print(f"  zones with zero demand    : {(zones['calls_2018'] == 0).sum()}")

    # Consistency check against the independent incident counts in PSLL.xlsx.
    corr = zones[["calls_2018", "psll_incidents"]].corr().iloc[0, 1]
    print(
        f"  cross-check vs PSLL counts: r={corr:.4f} "
        f"(our sum {total:,} vs PSLL sum {int(zones['psll_incidents'].sum()):,})"
    )

    # ---------------------------------------------------------------- hourly profile
    geo["hour"] = geo["call_time"].dt.hour
    geo["dow"] = geo["call_time"].dt.dayofweek  # 0 = Monday

    hourly = (
        geo.groupby(["key", "hour"]).size().rename("calls").reset_index()
    )
    hourly = hourly.merge(zones[["zone_id", "key"]], on="key", how="left")
    # Mean calls per hour-of-day slot: 365 days, so each (zone, hour) slot occurs 365 times.
    hourly["rate_per_hour"] = hourly["calls"] / 365.0
    hourly[["zone_id", "hour", "calls", "rate_per_hour"]].sort_values(
        ["zone_id", "hour"]
    ).to_csv(C.BUILD / "demand_hourly.csv", index=False)

    city_by_hour = geo.groupby("hour").size()
    peak_hour = int(city_by_hour.idxmax())
    quiet_hour = int(city_by_hour.idxmin())
    print(f"\n  hourly demand written     -> build/demand_hourly.csv")
    print(
        f"  city peak hour            : {peak_hour:02d}:00 "
        f"({city_by_hour.max():,} calls)   "
        f"quietest: {quiet_hour:02d}:00 ({city_by_hour.min():,} calls)"
    )
    print(
        f"  peak/quiet ratio          : "
        f"{city_by_hour.max() / city_by_hour.min():.2f}x  "
        f"(demand swings this much, but steps 5-6 measure hourly relocation at "
        f"only +0.15 to +0.34 points - see step6 for why)"
    )

    # ---------------------------------------------------------------- response times
    # Kept for step 3, which calibrates the travel-time model against them.
    resp = geo["response_min"]
    resp = resp[(resp > 0) & (resp < 180)]
    resp.to_frame("response_min").to_csv(C.BUILD / "response_times.csv", index=False)
    print(
        f"\n  real response times       : n={len(resp):,}  "
        f"median={resp.median():.1f} min  p90={resp.quantile(0.9):.1f} min"
        f"  -> build/response_times.csv"
    )

    summary = {
        "dispatch_records": int(len(calls)),
        "georeferenced_calls": int(len(geo)),
        "n_zones": int(len(zones_out)),
        "peak_hour": peak_hour,
        "quiet_hour": quiet_hour,
        "response_time_n": int(len(resp)),
        "response_time_median_min": float(resp.median()),
        "response_time_p90_min": float(resp.quantile(0.9)),
    }
    (C.BUILD / "step1_summary.json").write_text(json.dumps(summary, indent=2))

    P.attach(C.BUILD / "step1_summary.json", "step1",
             inputs=[C.STATIONS_XLSX, C.DISPATCH_XLSX],
             outputs=[C.BUILD / "zones.csv", C.BUILD / "demand_hourly.csv",
                      C.BUILD / "response_times.csv"],
             root=C.ROOT)
    print("\nDone.")


if __name__ == "__main__":
    main()
