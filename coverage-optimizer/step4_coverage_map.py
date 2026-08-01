"""
Step 4 - The feasibility map: what the 30-minute standard demands of Delhi.

This is the headline result, and it is produced BEFORE any optimizer is written -
deliberately. It answers a question the optimizer cannot: is the target even
reachable?

For each demand zone i:

    T_i = 30 min  -  on-scene care  -  travel(zone i -> nearest usable hospital)

T_i is the time an ambulance has to REACH zone i and still complete the whole
chain inside 30 minutes. Where T_i <= 0 the standard is unattainable no matter
where the fleet is parked - the hospital is simply too far. No amount of
relocation optimisation can recover those zones; only building or upgrading a
hospital can.

The result depends sharply on which facilities are counted as able to receive an
emergency patient, so both readings are reported rather than one being chosen:

  * ALL hospitals            - every amenity=hospital in OSM, including small
                               nursing homes that could not take a trauma case
  * EMERGENCY-TAGGED only    - those explicitly tagged emergency=yes in OSM

Outputs
-------
  figures/feasibility.png     - the two scenarios side by side
  figures/coverage_map.html   - an interactive Delhi map (open in a browser)
  build/feasibility.json      - the numbers, as {"scenarios": [...]}. Wrapped in a
                                 top-level object (rather than a bare JSON list, as
                                 before) so a provenance block can be attached to it.
                                 Nothing in this repository reads this file.

Run:  python coverage-optimizer/step4_coverage_map.py
"""
import json

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

import config as C
import provenance as P


def scenario(zones, tt_zone_hosp, hospitals, mask, label):
    """Compute the per-zone time budget T_i under a given set of usable hospitals."""
    sub = tt_zone_hosp[:, mask]
    nearest_time = sub.min(axis=1)
    budget = C.TOTAL_BUDGET_MIN - C.ON_SCENE_MIN - nearest_time

    weight = zones["demand_weight"].values
    uncoverable = budget <= 0

    return {
        "label": label,
        "n_hospitals": int(mask.sum()),
        "hospital_time_median_min": float(np.median(nearest_time)),
        "hospital_time_max_min": float(nearest_time.max()),
        "Ti_median_min": float(np.median(budget)),
        "Ti_min_min": float(budget.min()),
        "n_uncoverable_zones": int(uncoverable.sum()),
        "pct_demand_uncoverable": float(100 * weight[uncoverable].sum()),
        "_budget": budget,
        "_nearest_time": nearest_time,
        "_uncoverable": uncoverable,
    }


def plot_feasibility(zones, results):
    fig, axes = plt.subplots(2, 2, figsize=(13.5, 9))

    for col, res in enumerate(results):
        budget = res["_budget"]
        uncoverable = res["_uncoverable"]
        weight = zones["demand_weight"].values

        # Top row - the map of Delhi, coloured by time budget.
        ax = axes[0, col]
        ok = ~uncoverable
        ax.scatter(
            zones["lon"][ok], zones["lat"][ok],
            c=budget[ok], cmap="RdYlGn", vmin=0, vmax=20,
            s=40 + 4000 * weight[ok], edgecolors="#2d3748", linewidths=0.4,
            label="reachable",
        )
        if uncoverable.any():
            ax.scatter(
                zones["lon"][uncoverable], zones["lat"][uncoverable],
                c="#1a202c", marker="x", s=70, linewidths=2.0,
                label=f"UNCOVERABLE ({uncoverable.sum()})",
            )
        ax.set_title(
            f"{res['label']}  ({res['n_hospitals']} hospitals)\n"
            f"{res['pct_demand_uncoverable']:.1f}% of demand cannot meet 30 min",
            fontsize=11, fontweight="bold",
        )
        ax.set_xlabel("longitude")
        ax.set_ylabel("latitude" if col == 0 else "")
        ax.legend(fontsize=8, loc="lower left")
        ax.grid(alpha=0.25)

        # Bottom row - the distribution of the time budget.
        ax = axes[1, col]
        ax.hist(budget, bins=30, color="#2b6cb0", alpha=0.85)
        ax.axvline(0, color="#c53030", lw=2.5,
                   label="T_i = 0  (unattainable below this)")
        ax.axvline(np.median(budget), color="#2f855a", ls="--",
                   label=f"median T_i = {np.median(budget):.1f} min")
        ax.set_xlabel("T_i  =  time an ambulance has to reach the zone (min)")
        ax.set_ylabel("zones" if col == 0 else "")
        ax.legend(fontsize=8)
        ax.grid(alpha=0.25)

    fig.suptitle(
        "Is a 30-minute chain (ambulance -> scene -> hospital) achievable in Delhi?\n"
        "The answer depends entirely on which hospitals can receive an emergency patient",
        fontsize=13, fontweight="bold",
    )
    fig.tight_layout(rect=[0, 0, 1, 0.94])
    fig.savefig(C.FIGURES / "feasibility.png", dpi=140)
    plt.close(fig)


def build_interactive_map(zones, hospitals, results):
    import folium

    strict = results[1]  # the emergency-tagged scenario - the honest one
    budget = strict["_budget"]

    centre = [float(zones["lat"].mean()), float(zones["lon"].mean())]
    fmap = folium.Map(location=centre, zoom_start=11, tiles="cartodbpositron")

    demand_layer = folium.FeatureGroup(name="Demand zones (colour = time budget)")
    for i, row in zones.iterrows():
        t_i = budget[i]
        if t_i <= 0:
            colour, status = "#1a202c", "UNCOVERABLE"
        elif t_i < 5:
            colour, status = "#c53030", "very tight"
        elif t_i < 10:
            colour, status = "#dd6b20", "tight"
        else:
            colour, status = "#2f855a", "comfortable"

        folium.CircleMarker(
            location=[row["lat"], row["lon"]],
            radius=4 + 60 * row["demand_weight"],
            color=colour,
            fill=True,
            fill_color=colour,
            fill_opacity=0.75,
            weight=1,
            popup=folium.Popup(
                f"<b>{row['station_name']}</b><br>"
                f"calls in 2018: {int(row['calls_2018']):,}<br>"
                f"share of city demand: {100 * row['demand_weight']:.2f}%<br>"
                f"time budget T_i: <b>{t_i:.1f} min</b> ({status})",
                max_width=280,
            ),
        ).add_to(demand_layer)
    demand_layer.add_to(fmap)

    emergency = hospitals[hospitals["has_emergency_tag"]]
    hosp_layer = folium.FeatureGroup(name=f"Emergency hospitals ({len(emergency)})")
    for _, row in emergency.iterrows():
        folium.Marker(
            location=[row["lat"], row["lon"]],
            icon=folium.Icon(color="blue", icon="plus", prefix="fa"),
            popup=f"<b>{row['name']}</b><br>emergency=yes",
        ).add_to(hosp_layer)
    hosp_layer.add_to(fmap)

    all_layer = folium.FeatureGroup(
        name=f"All OSM hospitals ({len(hospitals)})", show=False
    )
    for _, row in hospitals.iterrows():
        folium.CircleMarker(
            location=[row["lat"], row["lon"]],
            radius=2, color="#3182ce", fill=True, fill_opacity=0.5, weight=0,
            popup=row["name"],
        ).add_to(all_layer)
    all_layer.add_to(fmap)

    folium.LayerControl(collapsed=False).add_to(fmap)

    out = C.FIGURES / "coverage_map.html"
    fmap.save(str(out))
    return out


def main():
    print("Step 4 - feasibility of the 30-minute standard\n")

    zones = pd.read_csv(C.BUILD / "zones.csv")
    hospitals = pd.read_csv(C.BUILD / "hospitals.csv")
    tt_zone_hosp = np.load(C.BUILD / "tt_zone_to_hospital.npy")

    all_mask = np.ones(len(hospitals), dtype=bool)
    er_mask = hospitals["has_emergency_tag"].values.astype(bool)

    results = [
        scenario(zones, tt_zone_hosp, hospitals, all_mask, "All OSM hospitals"),
        scenario(zones, tt_zone_hosp, hospitals, er_mask, "Emergency-capable only"),
    ]

    for res in results:
        print(f"  --- {res['label']} ({res['n_hospitals']} hospitals) ---")
        print(f"      nearest-hospital time : median {res['hospital_time_median_min']:.1f} min"
              f"  (worst {res['hospital_time_max_min']:.1f} min)")
        print(f"      time budget T_i       : median {res['Ti_median_min']:.1f} min"
              f"  (worst {res['Ti_min_min']:.1f} min)")
        print(f"      UNCOVERABLE zones     : {res['n_uncoverable_zones']} of {len(zones)}"
              f"  = {res['pct_demand_uncoverable']:.1f}% of all demand")
        print()

    print("  Interpretation:")
    print("  With every OSM 'hospital' counted, the 30-minute chain looks easy.")
    print("  Counting only facilities that can actually receive an emergency patient,")
    print(f"  {results[1]['pct_demand_uncoverable']:.0f}% of Delhi's demand CANNOT meet it "
          f"wherever the fleet parks.")
    print("  That gap is a hospital-siting problem, not a fleet-positioning problem -")
    print("  no relocation optimizer can close it. The optimizer's job is to maximise")
    print("  coverage of the demand that IS attainable.\n")

    plot_feasibility(zones, results)
    print(f"  chart -> figures/feasibility.png")

    try:
        out = build_interactive_map(zones, hospitals, results)
        print(f"  map   -> {out.relative_to(C.PKG)}  (open this in a browser)")
    except ImportError:
        print("  ! folium not installed - skipping the interactive map")

    payload = [
        {k: v for k, v in res.items() if not k.startswith("_")} for res in results
    ]
    (C.BUILD / "feasibility.json").write_text(
        json.dumps({"scenarios": payload}, indent=2), encoding="utf-8")
    P.attach(C.BUILD / "feasibility.json", "step4",
             inputs=[C.BUILD / "zones.csv", C.BUILD / "hospitals.csv",
                     C.BUILD / "tt_zone_to_hospital.npy"],
             outputs=[], root=C.ROOT)
    print("\nDone.")


if __name__ == "__main__":
    main()
