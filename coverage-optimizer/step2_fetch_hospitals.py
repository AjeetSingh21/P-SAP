"""
Step 2 - Source the hospital locations.

The dispatch datasets contain no hospitals at all, yet the 30-minute benchmark is
defined all the way to hospital arrival. Hospital coordinates are therefore pulled
from OpenStreetMap via the public Overpass API - free, no key, and citable.

This is a stated design decision, not a hidden assumption: the demand and the
response times are real Delhi data; the hospital layer is real OSM data; only the
ambulance fleet is synthesised - the candidate bases are written by step 3
(step3_traveltime.py:284-286) and the fleet sizes swept are step 5's
(step5_optimize.py:301-302).

The result is cached to build/hospitals.csv, so the network is hit only once.

Run:  python coverage-optimizer/step2_fetch_hospitals.py
      python coverage-optimizer/step2_fetch_hospitals.py --refresh
"""
import argparse
import json
import sys
import time

import pandas as pd
import requests

import config as C
import provenance as P

OVERPASS_ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
]

# Overpass rejects the default python-requests user-agent with HTTP 406, and its
# usage policy asks for an identifying one.
HEADERS = {
    "User-Agent": "PSAP-coverage-optimizer/1.0 (academic research; Delhi EMS coverage)",
    "Accept": "application/json",
}

# Emergency-capable facilities. `amenity=clinic` is deliberately excluded: a
# clinic cannot receive a trauma or cardiac patient off an ambulance.
QUERY = """
[out:json][timeout:90];
(
  node["amenity"="hospital"]({s},{w},{n},{e});
  way["amenity"="hospital"]({s},{w},{n},{e});
  relation["amenity"="hospital"]({s},{w},{n},{e});
);
out center tags;
"""


def fetch_overpass(query):
    last_error = None
    for endpoint in OVERPASS_ENDPOINTS:
        for attempt in range(2):
            try:
                print(f"  querying {endpoint} (attempt {attempt + 1}) ...")
                response = requests.post(
                    endpoint, data={"data": query}, headers=HEADERS, timeout=120
                )
                response.raise_for_status()
                return response.json()
            except Exception as exc:  # noqa: BLE001 - report and try the mirror
                last_error = exc
                print(f"    failed: {exc}")
                time.sleep(3)
    raise RuntimeError(f"all Overpass endpoints failed; last error: {last_error}")


def parse_elements(payload):
    rows = []
    for element in payload.get("elements", []):
        # Nodes carry lat/lon directly; ways and relations carry a computed centre.
        if element["type"] == "node":
            lat, lon = element.get("lat"), element.get("lon")
        else:
            centre = element.get("center") or {}
            lat, lon = centre.get("lat"), centre.get("lon")
        if lat is None or lon is None:
            continue

        tags = element.get("tags", {})
        rows.append(
            {
                "osm_id": element["id"],
                "osm_type": element["type"],
                "name": tags.get("name") or tags.get("name:en") or "(unnamed)",
                "lat": lat,
                "lon": lon,
                "emergency": tags.get("emergency", ""),
                "beds": tags.get("beds", ""),
                "operator": tags.get("operator", ""),
                "healthcare": tags.get("healthcare", ""),
            }
        )
    return pd.DataFrame(rows)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--refresh", action="store_true", help="re-query OSM even if cached"
    )
    args = parser.parse_args()

    out_path = C.BUILD / "hospitals.csv"
    if out_path.exists() and not args.refresh:
        cached = pd.read_csv(out_path)
        print(f"Step 2 - hospitals already cached: {len(cached)} -> {out_path}")
        print("       (pass --refresh to re-query OpenStreetMap)")
        # Still write the summary and stamp it. A cached run is a real run: it
        # produces the same hospitals.csv the rest of the pipeline reads, and if
        # it stayed unstamped the guard could never report the build as CURRENT.
        (C.BUILD / "step2_summary.json").write_text(
            json.dumps({"n_hospitals": int(len(cached)), "n_emergency_tagged": int((cached["has_emergency_tag"].astype(str).str.lower() == "true").sum()), "source": "cache"}, indent=2),
            encoding="utf-8")
        P.attach(C.BUILD / "step2_summary.json", "step2",
                 inputs=[], outputs=[out_path], root=C.ROOT)
        return

    print("Step 2 - fetching Delhi hospitals from OpenStreetMap\n")

    bbox = C.DELHI_BBOX
    query = QUERY.format(
        s=bbox["lat_min"], w=bbox["lon_min"], n=bbox["lat_max"], e=bbox["lon_max"]
    )

    try:
        payload = fetch_overpass(query)
    except RuntimeError as exc:
        print(f"\n  ERROR: {exc}")
        print("  OpenStreetMap could not be reached. Check the internet connection")
        print("  and re-run. Nothing was written.")
        sys.exit(1)

    hospitals = parse_elements(payload)
    if hospitals.empty:
        print("  ERROR: Overpass returned no hospitals. Nothing was written.")
        sys.exit(1)

    # Deduplicate: a hospital mapped as both a node and a building way appears twice.
    # Rounding to ~100 m collapses those into one facility.
    hospitals["dedup_key"] = (
        hospitals["lat"].round(3).astype(str) + "_" + hospitals["lon"].round(3).astype(str)
    )
    before = len(hospitals)
    hospitals = hospitals.drop_duplicates("dedup_key").drop(columns="dedup_key")
    print(f"\n  fetched {before} records, {len(hospitals)} after deduplication")

    # An explicit emergency=yes tag is the strongest signal a facility can receive
    # an ambulance. OSM tagging in Delhi is patchy, so this is recorded but not
    # used to filter - step 3 can restrict to it via --emergency-only.
    hospitals["has_emergency_tag"] = hospitals["emergency"].astype(str).str.lower().eq("yes")

    hospitals = hospitals.sort_values("name").reset_index(drop=True)
    hospitals.insert(0, "hospital_id", range(len(hospitals)))
    hospitals.to_csv(out_path, index=False)

    print(f"  hospitals written  : {len(hospitals)}  -> build/hospitals.csv")
    print(f"  tagged emergency=yes: {int(hospitals['has_emergency_tag'].sum())}")
    print(f"  named              : {int((hospitals['name'] != '(unnamed)').sum())}")
    print(
        f"  lat range {hospitals['lat'].min():.4f}-{hospitals['lat'].max():.4f}   "
        f"lon range {hospitals['lon'].min():.4f}-{hospitals['lon'].max():.4f}"
    )
    print("\n  sample:")
    for _, row in hospitals.head(8).iterrows():
        print(f"    {row['name'][:44]:46s} ({row['lat']:.4f}, {row['lon']:.4f})")

    (C.BUILD / "step2_summary.json").write_text(
        json.dumps({"n_hospitals": int(len(hospitals)),
                    "n_emergency_tagged": int(hospitals["has_emergency_tag"].sum()),
                    "source": "openstreetmap"}, indent=2),
        encoding="utf-8")
    P.attach(C.BUILD / "step2_summary.json", "step2",
             inputs=[], outputs=[out_path], root=C.ROOT)
    print("\nDone.")


if __name__ == "__main__":
    main()
