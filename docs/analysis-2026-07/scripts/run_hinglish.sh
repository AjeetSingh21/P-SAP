#!/usr/bin/env bash
# Hinglish vs English, on both local models. Four runs, same 20 labelled incidents.
#
# hinglish_test.py always asks Ollama for the tag `gemma3:7b`, so the model under test
# is swapped by repointing that alias. The alias is restored to the 1B at the end.
set -u
SP="C:/Users/ajeet/AppData/Local/Temp/scratch/E--PSAP/b8a0831a-9d56-481a-8a08-6943e6b81691/scratchpad"
KIT=/e/PSAP/training-kit
DATA="$SP/hinglish_calls.xlsx"
mkdir -p "$SP/hinglish_results"

log () { echo "[$(date +%H:%M:%S)] $*"; }

for MODEL in gemma3:1b gemma3:4b; do
    TAG=$(echo "$MODEL" | tr ':.' '__')
    log "switching gemma3:7b -> $MODEL"
    ollama cp "$MODEL" gemma3:7b >/dev/null 2>&1 || { log "alias failed for $MODEL"; continue; }

    for COL in english hinglish; do
        log "RUN $MODEL / $COL"
        ( cd "$KIT" && PYTHONIOENCODING=utf-8 OLLAMA_KEEP_ALIVE=30m \
            python hinglish_test.py "$DATA" --text-col "$COL" --type-col type --n 20 ) \
            > "$SP/hinglish_results/${TAG}_${COL}.log" 2>&1
        if [ -f "$KIT/build/hinglish_gemma.json" ]; then
            cp "$KIT/build/hinglish_gemma.json" "$SP/hinglish_results/${TAG}_${COL}.json"
            rm -f "$KIT/build/hinglish_gemma.json"
            log "  saved ${TAG}_${COL}.json"
        else
            log "  FAILED - no result (see ${TAG}_${COL}.log)"
        fi
    done
done

log "restoring gemma3:7b -> gemma3:1b"
ollama cp gemma3:1b gemma3:7b >/dev/null 2>&1
log "HINGLISH TESTS COMPLETE"
