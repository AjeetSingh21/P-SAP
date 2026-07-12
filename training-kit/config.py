"""
Point this at your data. Nothing else in the kit needs editing.

You fill in two things: where the file is, and which of your columns play which role.
Every other script reads this, so your column names never have to match ours.
"""
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "build"          # splits, metrics, reports land here
OUT.mkdir(exist_ok=True)

# ---------------------------------------------------------------- your data
# .xlsx / .xls / .csv / .parquet all work.
DATA_PATH = HERE / "your_data.xlsx"
SHEET = 0                      # sheet name or index; ignored for csv/parquet

# ---------------------------------------------------------------- your columns
# TEXT  = the free-text the model reads (the call transcript / incident narrative).
# TARGETS = what you want it to predict. Map a friendly name -> your column name.
#
# Add or remove targets freely. Each one is audited and trained independently, so a
# target that turns out to be leaky can be dropped without touching the others.
COLUMNS = {
    "text": "incident_description",

    "targets": {
        # friendly_name        : your column name
        "nature":               "Nature of call",
        "count":                "vehicle_count",
        "vehicles":             "vehicles_in_incident",
    },

    # Optional. Leave as None if you don't have them. These are not used for training —
    # the audit reports on them, because they are what the coverage optimizer needs.
    "timestamp":  None,        # e.g. "call_time"
    "latitude":   None,
    "longitude":  None,
    "unit_id":    None,        # the vehicle actually sent  <- the expert demonstration
    "hospital":   None,        # where the patient was taken
}

# Which target is the headline classification you'll report on.
PRIMARY_TARGET = "nature"

# Targets that are lists (comma/slash separated) rather than a single value.
MULTI_LABEL_TARGETS = {"vehicles"}

# ---------------------------------------------------------------- audit thresholds
# A target whose label appears verbatim inside the input text this often is LEAKY:
# the model can score well by copying rather than reasoning, and the score is a lie.
# 0.20 is deliberately strict. sample1000 scored 0.46 on nature and 0.92 on vehicles.
LEAKAGE_FAIL = 0.20

# A target where the single most common value covers this much of the data is
# DEGENERATE: a model that always guesses that value already looks good, so accuracy
# tells you nothing. Report macro-F1 against the majority baseline instead.
DEGENERATE_FAIL = 0.60

# ---------------------------------------------------------------- training
SEED = 42
TEST_FRAC = 0.20
BASE_MODEL = "google/gemma-2b-it"
EPOCHS = 4
LORA_R = 16
LEARNING_RATE = 2e-4
MAX_LEN = 512

PROMPT = "Incident: {text}\n\nResponse:\n"
