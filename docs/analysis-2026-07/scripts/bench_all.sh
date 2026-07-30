#!/usr/bin/env bash
# Benchmark every candidate model on PSAP's real 30-call harness.
#
# The app hardcodes the Ollama tag `gemma3:7b`, so each candidate is temporarily
# aliased to that tag, scored, then the alias is put back to the 1B at the end.
# Each model's report is saved separately; the repo's own report is restored last
# so PROJECT_STATUS's numbers stay valid.

set -u
SP="C:/Users/ajeet/AppData/Local/Temp/scratch/E--PSAP/b8a0831a-9d56-481a-8a08-6943e6b81691/scratchpad"
EVAL=/e/PSAP/call-agent/mtp2_eval
RESULTS="$SP/results"
mkdir -p "$RESULTS"

CANDIDATES=("qwen2.5:3b" "llama3.2:3b" "qwen2.5:1.5b")

log () { echo "[$(date +%H:%M:%S)] $*"; }

for MODEL in "${CANDIDATES[@]}"; do
    SAFE=$(echo "$MODEL" | tr ':.' '__')
    OUT="$RESULTS/e2e_${SAFE}_report.json"

    if [ -f "$OUT" ]; then log "SKIP $MODEL (already scored)"; continue; fi

    log "PULL $MODEL"
    if ! ollama pull "$MODEL" 2>&1 | tail -2; then
        log "FAILED to pull $MODEL - skipping"; continue
    fi

    log "ALIAS $MODEL -> gemma3:7b"
    ollama cp "$MODEL" gemma3:7b >/dev/null 2>&1 || { log "alias failed"; continue; }

    BASE=$(stat -c %Y "$EVAL/e2e_v2_report.json" 2>/dev/null || echo 0)

    log "RUN 30-call benchmark on $MODEL (this takes a while)"
    ( cd "$EVAL" && PYTHONIOENCODING=utf-8 OLLAMA_KEEP_ALIVE=30m \
        python e2e_live.py > "$SP/run_${SAFE}.log" 2>&1 )

    NOW=$(stat -c %Y "$EVAL/e2e_v2_report.json" 2>/dev/null || echo 0)
    if [ "$NOW" != "$BASE" ]; then
        cp "$EVAL/e2e_v2_report.json" "$OUT"
        cp "$EVAL/e2e_v2_calls.json"  "$RESULTS/e2e_${SAFE}_calls.json"
        SCORE=$(python -c "import json;print(json.load(open(r'$OUT'))['END_TO_END_task_success (extraction crit + correct services)'])" 2>/dev/null)
        log "DONE $MODEL  ->  task_success=$SCORE"
    else
        log "FAILED $MODEL - no report written (see run_${SAFE}.log)"
    fi
done

log "restoring gemma3:7b alias to the 1B and putting your original report back"
ollama cp gemma3:1b gemma3:7b >/dev/null 2>&1
cp "$SP/backup_reports/e2e_v2_report.json" "$EVAL/e2e_v2_report.json"
cp "$SP/backup_reports/e2e_v2_calls.json"  "$EVAL/e2e_v2_calls.json"
log "ALL BENCHMARKS COMPLETE"
