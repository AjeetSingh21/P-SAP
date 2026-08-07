"""Where is each ambulance actually based, and does THAT distance predict response time?

THE QUESTION THIS ANSWERS
-------------------------
`recalibrate_on_ambulances.py` found that distance from an incident to its nearest POLICE
STATION explains none of ambulance response time: flat at ~16 min from 0.5 km to 8 km,
Pearson -0.002 over 170,913 runs. Two explanations were possible and the data could not
separate them:

  (a) ambulances are not based at police stations, so the distance measured is to a point
      the vehicle never departed from — the model form is fine, the geometry is wrong;
  (b) response time is dominated by dispatch and availability rather than travel, in which
      case no distance measure will predict it and the model form itself is refuted.

The difference matters enormously. Under (a) the optimizer is fixable. Under (b) its whole
premise — that parking vehicles closer to demand buys response time — is unsupported by
the only real ambulance data in the project.

HOW A BASE IS INFERRED
----------------------
The log records where each ambulance WENT, never where it started. But a vehicle that
serves a beat leaves a spatial fingerprint, and its FASTEST runs are the ones that started
nearest the base. So each vehicle's base is estimated two ways, and both are reported
because agreement between them is the only check available:

  CENTROID   geometric median of all that vehicle's incidents. Robust to the long tail of
             cross-city runs in a way the mean is not.
  FAST-QUANTILE  geometric median of only its quickest decile of runs. Noisier (fewer
             points) but much less contaminated by trips that began somewhere else.

Then the decisive test: recompute distance as inferred-base -> incident and re-run exactly
the correlation that failed before. If travel matters, this distance must predict time.

    python coverage-optimizer/infer_ambulance_bases.py
"""
import numpy as np
import pandas as pd

import config as C
from step3_traveltime import haversine_matrix
from recalibrate_on_ambulances import load_ambulance_runs, AMBULANCE_XLSX

MIN_RUNS = 50          # below this a vehicle's fingerprint is noise
FAST_QUANTILE = 0.10   # "started near the base" proxy


def geometric_median(lat, lon, iters=60):
    """Weiszfeld. The mean is pulled by cross-city outliers; this is not."""
    p = np.array([np.median(lat), np.median(lon)], dtype=float)
    pts = np.column_stack([lat, lon])
    for _ in range(iters):
        d = np.sqrt(((pts - p) ** 2).sum(axis=1))
        d = np.maximum(d, 1e-9)
        w = 1.0 / d
        new = (pts * w[:, None]).sum(axis=0) / w.sum()
        if np.allclose(new, p, atol=1e-10):
            break
        p = new
    return float(p[0]), float(p[1])


def main() -> None:
    d = pd.read_excel(AMBULANCE_XLSX, sheet_name="all")
    d.columns = [str(c).strip() for c in d.columns]
    lat = pd.to_numeric(d["LAT"], errors="coerce")
    lon = pd.to_numeric(d["LONG"], errors="coerce")
    rt = pd.to_numeric(d["Response time (in secs)"], errors="coerce") / 60.0
    runs = pd.DataFrame({"veh": d["Vehicle"].astype(str).str.strip(),
                         "lat": lat, "lon": lon, "rt": rt}).dropna()
    b = C.DELHI_BBOX
    runs = runs[runs.lat.between(b["lat_min"], b["lat_max"])
                & runs.lon.between(b["lon_min"], b["lon_max"])]
    runs = runs[(runs.rt > 0) & (runs.rt < runs.rt.quantile(0.999))]

    print("=" * 78)
    print("DO THE CALL-SIGN PREFIXES ENCODE A LOCATION?")
    print("=" * 78)
    runs["prefix"] = runs["veh"].str.extract(r"^([A-Za-z]+)")[0].str.upper()
    pre = runs.groupby("prefix").agg(runs_=("rt", "size"), vehicles=("veh", "nunique"),
                                     lat=("lat", "median"), lon=("lon", "median"))
    pre = pre[pre.runs_ >= 200].sort_values("runs_", ascending=False)
    print(f"  {'prefix':8}{'vehicles':>9}{'runs':>9}   median position      spread(km)")
    for p, r in pre.head(14).iterrows():
        sub = runs[runs.prefix == p]
        sp = np.median(haversine_matrix([r.lat], [r.lon], sub.lat, sub.lon)[0])
        print(f"  {p:8}{int(r.vehicles):>9}{int(r.runs_):>9}   "
              f"{r.lat:.4f},{r.lon:.4f}   {sp:6.2f}")
    print("\n  A prefix that names a base would show a SMALL spread. A large spread means")
    print("  the prefix is a fleet/operator code, not a location.")

    # ---------------------------------------------------------------- per-vehicle bases
    print("\n" + "=" * 78)
    print("PER-VEHICLE INFERRED BASES")
    print("=" * 78)
    rows = []
    for v, g in runs.groupby("veh"):
        if len(g) < MIN_RUNS:
            continue
        clat, clon = geometric_median(g.lat.values, g.lon.values)
        fast = g[g.rt <= g.rt.quantile(FAST_QUANTILE)]
        flat_, flon_ = geometric_median(fast.lat.values, fast.lon.values)
        spread = float(np.median(haversine_matrix([clat], [clon], g.lat, g.lon)[0]))
        agree = float(haversine_matrix([clat], [clon], [flat_], [flon_])[0][0])
        rows.append({"veh": v, "n": len(g), "clat": clat, "clon": clon,
                     "flat": flat_, "flon": flon_, "spread_km": spread,
                     "centroid_vs_fast_km": agree})
    bases = pd.DataFrame(rows)
    print(f"  vehicles with >= {MIN_RUNS} runs: {len(bases)} of {runs.veh.nunique()}")
    print(f"  median spread of a vehicle's incidents about its centroid : "
          f"{bases.spread_km.median():.2f} km")
    print(f"  median gap between the two base estimates                 : "
          f"{bases.centroid_vs_fast_km.median():.2f} km")
    print("\n  A tight spread + a small gap = a real beat with a real base.")
    print("  A wide spread = the vehicle roams, and no single base explains it.")

    # ---------------------------------------------------------------- THE decisive test
    print("\n" + "=" * 78)
    print("DECISIVE TEST - does base->incident distance predict response time?")
    print("=" * 78)
    m = runs.merge(bases[["veh", "clat", "clon", "flat", "flon"]], on="veh")
    z = pd.read_csv(C.BUILD / "zones.csv")
    tests = {
        "nearest police station (the old model)":
            haversine_matrix(m.lat, m.lon, z.lat, z.lon).min(axis=1),
        "inferred base - centroid":
            np.array([haversine_matrix([a], [b], [c], [e])[0][0]
                      for a, b, c, e in zip(m.clat, m.clon, m.lat, m.lon)]),
        "inferred base - fastest decile":
            np.array([haversine_matrix([a], [b], [c], [e])[0][0]
                      for a, b, c, e in zip(m.flat, m.flon, m.lat, m.lon)]),
    }
    print(f"  n = {len(m):,} runs across {m.veh.nunique()} vehicles\n")
    print(f"  {'distance measure':40}{'Pearson':>9}{'Spearman':>10}   median km")
    for name, dist in tests.items():
        pr = float(np.corrcoef(dist, m.rt)[0, 1])
        sr = float(pd.Series(dist).corr(m.rt, method="spearman"))
        print(f"  {name:40}{pr:>+9.4f}{sr:>+10.4f}   {np.median(dist):8.2f}")

    best = tests["inferred base - centroid"]
    print("\n  response time by distance from the INFERRED BASE:")
    for lo, hi in [(0, .5), (.5, 1), (1, 2), (2, 4), (4, 8), (8, 100)]:
        k = (best >= lo) & (best < hi)
        if k.sum() > 50:
            print(f"    {lo:4.1f}-{hi:<5.1f} km  n={k.sum():>7,}  median {m.rt[k].median():5.1f} min")

    out = C.BUILD / "ambulance_inferred_bases.csv"
    bases.to_csv(out, index=False)
    print(f"\n  wrote {out}")


if __name__ == "__main__":
    main()
