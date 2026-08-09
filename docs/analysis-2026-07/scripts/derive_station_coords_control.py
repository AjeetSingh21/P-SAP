"""Can a police station's coordinates be recovered from CATS dispatch addresses? No.

WHY THIS EXISTS
---------------
`text-analyzer/Data/PSLL.xlsx` lists 175 Delhi police stations and the coverage build uses
174 of them (two rows are the same station spelled differently and are merged). That is
correct — nothing is dropped in error.

But Delhi has more stations than PSLL lists. LAXMI NAGAR, MOHAN GARDEN and KALINDI KUNJ are
real and absent, so the project has no coordinates for them and any address in those areas
cannot resolve to a zone.

`datasets/ambulance-2018.xlsx` carries LAT/LONG on every dispatch, so deriving the missing
coordinates from the addresses that name each area looked like the same move that produced
the locality gazetteer. It is not, and this script is why.

THE POSITIVE CONTROL IS THE WHOLE POINT
---------------------------------------
Run the derivation on stations whose real coordinates are already known and measure the
error. Anything that cannot recover a known answer cannot be trusted with an unknown one.
Measured 9 August 2026:

    median error across 10 control stations : 4.7 km
    worst (NARELA, on 5,036 rows)           : 23.6 km
    p90 spread of the rows themselves       : 16-24 km, on EVERY station

More rows made it worse, not better. `Patient Address` and `LAT`/`LONG` do not describe the
same place — the address appears to be the patient's home and the coordinate the pickup.

WHAT THE ERROR COSTS
--------------------
`build/traveltime_params.json` fits 5.754 minutes per straight-line km. A zone sited 4.7 km
from the truth therefore fabricates about 27 minutes of ETA, and the worst case over two
hours. A demand zone is also an ambulance BASE in this model, so the error compounds: every
travel time computed from that base is wrong, in both directions, for every incident.

So the three stations stay unmodelled and the gap is documented instead. Real coordinates
from an authoritative source would fix it in an afternoon; guessed ones would be undetectable
and permanent.

    python docs/analysis-2026-07/scripts/derive_station_coords_control.py
"""

import pandas as pd, numpy as np
from pathlib import Path
import sys

ROOT = Path("D:/PSAP/psap")
sys.path.insert(0, str(ROOT / "coverage-optimizer"))
import config as C

BBOX = C.DELHI_BBOX
z = pd.read_csv(ROOT / "coverage-optimizer/build/zones.csv")

df = pd.read_excel(ROOT / "datasets" / "ambulance-2018.xlsx", sheet_name="all",
                   usecols=["Patient Address", "LAT", "LONG"])
df = df.dropna(subset=["LAT", "LONG"])
lat = pd.to_numeric(df["LAT"], errors="coerce")
lon = pd.to_numeric(df["LONG"], errors="coerce")
ok = lat.between(BBOX["lat_min"], BBOX["lat_max"]) & lon.between(BBOX["lon_min"], BBOX["lon_max"])
df, lat, lon = df[ok], lat[ok], lon[ok]
addr = df["Patient Address"].astype(str).str.upper()

CONTROLS = ["SAROJINI NAGAR", "NARELA", "BAWANA", "SAKET", "DWARKA NORTH",
            "MAYUR VIHAR", "KALKAJI", "PUNJABI BAGH", "BURARI", "MEHRAULI"]

print(f"{'station':16}{'n':>6}{'error km':>10}{'p90 spread km':>15}")
print("-" * 50)
errs = []
for name in CONTROLS:
    row = z[z["station_name"].astype(str).str.upper().str.strip() == name]
    if not len(row):
        continue
    true_lat, true_lon = float(row.iloc[0]["lat"]), float(row.iloc[0]["lon"])
    m = addr.str.contains(name, regex=False, na=False)
    n = int(m.sum())
    if n < 20:
        print(f"{name:16}{n:>6}{'too few':>10}")
        continue
    la, lo = lat[m], lon[m]
    dlat, dlon = float(la.median()), float(lo.median())
    err = float(np.hypot((dlat - true_lat) * 111.0, (dlon - true_lon) * 97.0))
    spread = float(np.hypot((la - dlat) * 111.0, (lo - dlon) * 97.0).quantile(0.9))
    errs.append(err)
    print(f"{name:16}{n:>6}{err:>10.1f}{spread:>15.1f}")

if errs:
    print("-" * 50)
    print(f"median error across controls: {np.median(errs):.1f} km")
    print(f"worst error                 : {max(errs):.1f} km")
    print("\nA demand zone sited this far from the truth places an ambulance base")
    print("in the wrong part of the city, and every travel time from it is fiction.")
