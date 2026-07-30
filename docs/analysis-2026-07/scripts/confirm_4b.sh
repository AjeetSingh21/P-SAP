#!/usr/bin/env bash
# Confirm the 4B's 0.633 by repeating the 30-call benchmark. One run is not a result:
# the 1B moved between 0.367 and 0.467 across five runs, so a single 4B number could be
# luck. Two more runs give a range to report instead of a point.
set -u
SP="C:/Users/ajeet/AppData/Local/Temp/scratch/E--PSAP/b8a0831a-9d56-481a-8a08-6943e6b81691/scratchpad"
EVAL=/e/PSAP/call-agent/mtp2_eval
RESULTS="$SP/results"

log () { echo "[$(date +%H:%M:%S)] $*"; }

for RUN in 2 3; do
    OUT="$RESULTS/e2e_4b_run${RUN}_report.json"
    [ -f "$OUT" ] && { log "SKIP run $RUN (already done)"; continue; }

    BASE=$(stat -c %Y "$EVAL/e2e_v2_report.json" 2>/dev/null || echo 0)
    log "RUN $RUN of the 30-call benchmark on gemma3:4b"
    ( cd "$EVAL" && PYTHONIOENCODING=utf-8 python e2e_live.py > "$SP/run_4b_r${RUN}.log" 2>&1 )

    NOW=$(stat -c %Y "$EVAL/e2e_v2_report.json" 2>/dev/null || echo 0)
    if [ "$NOW" != "$BASE" ]; then
        cp "$EVAL/e2e_v2_report.json" "$OUT"
        cp "$EVAL/e2e_v2_calls.json"  "$RESULTS/e2e_4b_run${RUN}_calls.json"
        S=$(python -c "import json;print(json.load(open(r'$OUT'))['END_TO_END_task_success (extraction crit + correct services)'])")
        log "  run $RUN -> task_success=$S"
    else
        log "  run $RUN FAILED (see run_4b_r${RUN}.log)"
    fi
done

log "ALL RUNS DONE"
python - <<'PY'
import glob, json, os, statistics
fs = sorted(glob.glob(r"C:/Users/ajeet/AppData/Local/Temp/scratch/E--PSAP/b8a0831a-9d56-481a-8a08-6943e6b81691/scratchpad/results/e2e_4b*_report.json"))
key = 'END_TO_END_task_success (extraction crit + correct services)'
vals = []
print(f"\n{'run':28} {'task_success':>13} {'field_acc':>10} {'secs':>6}")
for f in fs:
    d = json.load(open(f))
    vals.append(d[key])
    print(f"{os.path.basename(f):28} {d[key]:>13} {d['AGENT1_extraction']['field_acc_lenient']:>10} {d['secs']:>6}")
if len(vals) > 1:
    print(f"\ngemma3:4b task success over {len(vals)} runs: "
          f"min {min(vals)}  max {max(vals)}  mean {statistics.mean(vals):.3f}")
    print(f"gemma3:1b, for comparison, over 5 runs: min 0.367  max 0.467  mean 0.413")
PY
