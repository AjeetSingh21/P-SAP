"""
Shared configuration for the PSAP ambulance coverage optimizer.

All paths are relative to the repository root (D:/PSAP), so scripts can be run
either locally or on Kaggle by overriding ROOT.
"""
from pathlib import Path

# ---------------------------------------------------------------- paths
ROOT = Path(__file__).resolve().parent.parent
PKG = Path(__file__).resolve().parent

DATA_IN = ROOT / "text-analyzer" / "Data"
STATIONS_XLSX = DATA_IN / "PSLL.xlsx"                     # 175 police stations + lat/lon
DISPATCH_XLSX = DATA_IN / "Delhi_Accident_2018_data.xlsx"  # 139,685 dispatch records, 2018
CRASHES_XLSX = DATA_IN / "Police Data_Delhi.xlsx"          # 2,270 georeferenced fatal crashes

BUILD = PKG / "build"      # generated intermediate data
FIGURES = PKG / "figures"  # generated charts and maps
BUILD.mkdir(exist_ok=True)
FIGURES.mkdir(exist_ok=True)

# ---------------------------------------------------------------- service standard
# The benchmark: for 95% of demand, the whole chain
#   ambulance base -> incident  +  on-scene care  +  incident -> hospital
# must complete within TOTAL_BUDGET_MIN.
TOTAL_BUDGET_MIN = 30.0
ON_SCENE_MIN = 10.0      # time spent stabilising the patient at the scene
COVERAGE_TARGET = 0.95   # the alpha in "cover 95% of demand"

# ---------------------------------------------------------------- travel time
# Straight-line distance underestimates real driving distance. Neither value below is
# calibrated. step3_traveltime.py:133-136 shows detour factor and speed are not
# separately identifiable from the fit against the 5,074 real dispatch->on-scene times,
# so DEFAULT_DETOUR_FACTOR is fixed at a standard urban value and the real calibrated
# speed (~14.6 km/h) is derived from it there, not the 22.0 below. These are defaults;
# step3 overwrites them in build/traveltime_params.json.
DEFAULT_DETOUR_FACTOR = 1.4    # road distance / straight-line distance
DEFAULT_SPEED_KMH = 22.0       # placeholder only; step3 measures ~14.6 km/h

# Delhi bounding box, used to reject bad coordinates.
DELHI_BBOX = dict(lat_min=28.35, lat_max=28.95, lon_min=76.80, lon_max=77.45)

# ---------------------------------------------------------------- fleet
# FLEET_SIZE is an assumption with no source anywhere in this repository - not a
# documented figure for Delhi's CATS fleet, just a round number chosen because no
# ambulance data exists in the source datasets. It is NOT the fleet size baked into
# build/alloc_static.npy - the live demo dispatches from the published 95%-target
# fleet (solved in step5_optimize.py), not from FLEET_SIZE.
FLEET_SIZE = 150
