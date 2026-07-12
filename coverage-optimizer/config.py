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
# Straight-line distance underestimates real driving distance. The detour factor
# and average speed below are CALIBRATED against the 5,074 real dispatch->on-scene
# times in the 2018 dispatch log (see step3_traveltime.py). These are defaults;
# step3 overwrites them in build/traveltime_params.json.
DEFAULT_DETOUR_FACTOR = 1.4    # road distance / straight-line distance
DEFAULT_SPEED_KMH = 22.0       # mean effective speed in Delhi traffic

# Delhi bounding box, used to reject bad coordinates.
DELHI_BBOX = dict(lat_min=28.35, lat_max=28.95, lon_min=76.80, lon_max=77.45)

# ---------------------------------------------------------------- fleet
# Delhi's CATS ambulance fleet is roughly this size. No ambulance data exists in
# the source datasets, so the fleet is synthesised and this is a stated assumption.
FLEET_SIZE = 150
