"""Run Agent 1 against 154 REAL Delhi FIRs written in code-mixed Hindi.

This replaces the 20 Hinglish calls I wrote by hand. These are real police documents,
2013-2015, 11 North Delhi stations, 100% code-mixed Devanagari + English.

WHAT CAN HONESTLY BE SCORED, AND WHAT CANNOT
--------------------------------------------
The labels come from LEGAL SECTIONS, which is a finding recorded separately from the
narrative — so they are real labels, not the text restated. But they describe the legal
OUTCOME, while the project's `severity` describes URGENCY AT THE MOMENT OF THE CALL.
Those are related, not identical, so this does not assert "fatal == critical".

Four things are scored, weakest assumption first:

  1. FORMAT VALIDITY  — does a 4B model emit the schema at all on 5,000 characters of
     Hindi? No label needed. If this fails, nothing else matters.
  2. TYPE             — every one of these 154 carries IPC 279 (rash/negligent driving),
     so every one IS a road accident. `accident` is unambiguous here.
  3. LOCATION FOUND   — all 154 have a street address. Did it extract anything?
  4. SEVERITY ORDERING — not "fatal must equal critical", but: does the model rank
     FATAL cases higher on average than INJURY-only cases? That tests whether it reads
     Hindi well enough to feel the difference, without me inventing a mapping.

CAVEAT, stated up front: an FIR is written by an officer afterwards, not spoken by a
caller in distress. This measures reading Indian emergency Hindi. It does not measure
handling a panicked phone call.
"""
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

import pandas as pd

# Derived from this file's own location. Every path here was hardcoded to `E:/PSAP/...`,
# a drive and layout that predate the repository merge, so this script could not run on
# the machine it was written for — and neither could `run_fir_test.ps1`, which calls it.
ROOT = Path(__file__).resolve().parents[3]

sys.path.insert(0, str(ROOT / "call-agent" / "frontend"))
sys.path.insert(0, str(ROOT / "docs" / "analysis-2026-07" / "scripts"))

import extract_v2                                    # noqa: E402
import fir_full                                      # noqa: E402

HOST = "http://localhost:11434"
MODEL = "gemma3:7b"          # the alias — points at gemma3:4b
RANK = {"low": 0, "medium": 1, "high": 2, "critical": 3}
OUT = ROOT / "docs" / "analysis-2026-07" / "results"
COLUMNS = ["file", "label", "valid", "type", "sev", "locout", "deva"]

# Results are written into results/private/, which is gitignored, because the rows
# carry street addresses lifted straight out of the FIRs. sanitise_fir_results.py
# then writes the publishable copy alongside, with the address replaced by its
# length. Writing here rather than to the public path is what stops a re-run
# quietly putting addresses back into a committed file.
#
# Each run lands in its own file, because every earlier run is the baseline for
# the change that came after it and overwriting one destroys the comparison:
#
#   fir_agent1_results.csv                 before any Hindi fix   105/154 accident
#   fir_agent1_results_after_fix.csv       after aag/aage fix     142/154
#   fir_agent1_results_v3_spellingfix.csv  after एक्सीडेन्ट etc   this run
RESULTS = OUT / "private" / "fir_agent1_results_v3_spellingfix.csv"


def ask(prompt: str) -> str:
    body = json.dumps({
        "model": MODEL, "prompt": prompt, "system": "",
        "options": {"temperature": 0.0}, "format": "json",
        "stream": False, "keep_alive": "30m",
    }).encode()
    req = urllib.request.Request(f"{HOST}/api/generate", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.loads(r.read().decode()).get("response", "")


def main() -> None:
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 0

    seen: dict[str, Path] = {}
    for p in (ROOT / "datasets" / "FIR_delhi_north").rglob("*.html"):
        seen.setdefault(p.name, p)
    firs = [fir_full.parse(p) for p in seen.values()]
    for f in firs:
        f["severity_label"] = ("FATAL" if f["fatal"] else
                               "grievous" if f["grievous"] else
                               "injury" if f["hurt"] else "rash only")
    if limit:
        firs = firs[:limit]

    # This run takes hours. Every answer is written the moment it arrives and
    # already-answered FIRs are skipped, so an interrupted run resumes instead
    # of starting over — re-running the same command is always safe.
    done: set[str] = set()
    if RESULTS.exists():
        done = set(pd.read_csv(RESULTS)["file"].astype(str))
    todo = [f for f in firs if f["file"] not in done]

    print(f"testing Agent 1 on {len(firs)} real Hindi FIRs "
          f"(model {MODEL})", flush=True)
    if done:
        print(f"  resuming — {len(done)} already done, {len(todo)} to go", flush=True)
    print(flush=True)

    def save(row: dict) -> None:
        RESULTS.parent.mkdir(parents=True, exist_ok=True)
        header = not RESULTS.exists()
        pd.DataFrame([row], columns=COLUMNS).to_csv(
            RESULTS, mode="a", header=header, index=False, encoding="utf-8")

    # ABORT ON A RUN OF FAILURES INSTEAD OF RECORDING THEM AS RESULTS.
    #
    # A run started with too little free memory got HTTP 500 on every request — Ollama
    # could not allocate the model — and this loop dutifully wrote 149 rows of valid=0
    # and reported "0% accident". Two harms: the score is garbage, and because resume
    # skips filenames already present, those rows then BLOCKED the real re-run. An
    # environment failure had disguised itself as a measurement.
    #
    # Nothing here can recover from Ollama being down, so the only correct response is
    # to stop and say so. One-off failures are still tolerated and recorded.
    CONSECUTIVE_LIMIT = 5
    consecutive = 0

    t0 = time.time()
    for i, f in enumerate(todo, 1):
        text = f["narrative"][:6000]
        try:
            raw = extract_v2.parse_json(ask(extract_v2.EXTRACTION_PROMPT_V2.format(
                conversation=text)))
            consecutive = 0
        except Exception as exc:                      # noqa: BLE001
            consecutive += 1
            print(f"\r  {i}/{len(todo)}  FAILED {type(exc).__name__}: {exc}", flush=True)
            if consecutive >= CONSECUTIVE_LIMIT:
                sys.exit(
                    f"\nABORTED after {consecutive} consecutive failures — this is the "
                    f"environment, not the data.\n"
                    f"  Check Ollama is serving and has memory:  ollama ps\n"
                    f"  The model needs ~3 GB free; close other applications.\n"
                    f"  Nothing was written for these, so re-running resumes cleanly.")
            save({"file": f["file"], "label": f["severity_label"], "valid": 0,
                  "type": "", "sev": "", "locout": "",
                  "deva": f["devanagari_chars"]})
            continue

        out = extract_v2.post_process(raw, text) if raw else {}
        save({
            "file": f["file"],
            "label": f["severity_label"],
            "valid": int(bool(raw)),
            "type": out.get("type", ""),
            "sev": out.get("severity", ""),
            "locout": (out.get("location") or "").strip(),
            "deva": f["devanagari_chars"],
        })
        print(f"\r  {i}/{len(todo)}  ({time.time()-t0:.0f}s)", end="", flush=True)

    df = pd.read_csv(RESULTS).fillna({"type": "", "sev": "", "locout": ""})

    n = len(df)
    print("\n\n" + "=" * 78)
    print(f"AGENT 1 ON {n} REAL DELHI FIRs (code-mixed Hindi)")
    print("=" * 78)
    print(f"  1. emitted valid schema   : {df.valid.sum():>3}/{n}  ({df.valid.mean():.0%})")
    print(f"  2. type == 'accident'     : {(df.type=='accident').sum():>3}/{n}  "
          f"({(df.type=='accident').mean():.0%})")
    found = df["locout"].astype(str).str.len() > 1
    print(f"  3. found a location       : {found.sum():>3}/{n}  ({found.mean():.0%})")

    print("\n  what types did it return?")
    print("     " + df.type.value_counts().to_string().replace("\n", "\n     "))

    print("\n  4. severity ordering — does it rank fatal above injury-only?")
    df["rank"] = df.sev.map(RANK)
    for lab in ("FATAL", "grievous", "injury"):
        s = df[df.label == lab]["rank"].dropna()
        if len(s):
            print(f"     {lab:10} n={len(s):>3}   mean severity rank {s.mean():.2f}")
    fat = df[df.label == "FATAL"]["rank"].dropna()
    inj = df[df.label == "injury"]["rank"].dropna()
    if len(fat) and len(inj):
        d = fat.mean() - inj.mean()
        print(f"\n     gap (fatal - injury) = {d:+.2f}   "
              f"{'ORDERS CORRECTLY' if d > 0 else 'DOES NOT ORDER'}")

    print("\n  severity distribution returned:")
    print("     " + df.sev.value_counts().to_string().replace("\n", "\n     "))
    print(f"\n  wrote {RESULTS}")

    # Refresh the publishable copy so the address-bearing file never has to be the
    # one anyone reaches for.
    import sanitise_fir_results                       # noqa: PLC0415
    print()
    sanitise_fir_results.main()


if __name__ == "__main__":
    main()
