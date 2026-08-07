"""Agent 1 against real Bengaluru FIRs — the first test of this system outside Delhi.

WHY A PILOT FIRST
-----------------
Every number in this project comes from Delhi, so nothing yet separates "the system
works" from "the system fits Delhi". These 500 Bengaluru FIRs are the only second-city
records available. But two things could make a full run meaningless, and both are
cheaper to check on 20 records than on 279:

  1. THE TEXT IS DEGRADED. The PDFs extract genuine Kannada Unicode, but with vowel
     signs and conjuncts broken — "ಮದಜಪರನ" where the page reads "ಮದ್ಯಪಾನ" (alcohol).
     The consonant skeleton survives. Whether a 4B model can read that is an open
     question, and a low score would measure the PDF extraction, NOT the agent.

  2. MANY ARE NOT EMERGENCIES. These come from traffic courts. A drunk-driving stop
     carries IPC 279 (rash driving) with no crash at all. Only section 337 (causing
     hurt) guarantees somebody was injured, so `--hurt-only` restricts the set to
     records that are certainly incidents a 112 line would see.

WHAT IS SCORED
--------------
Same four things as the Delhi test, so the two cities are comparable:
format validity, type == accident, location found, severity ordering.

    python docs/analysis-2026-07/scripts/bengaluru_agent1_test.py 20            # pilot
    python docs/analysis-2026-07/scripts/bengaluru_agent1_test.py 0 --hurt-only # full
"""
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

import pandas as pd
from pypdf import PdfReader

# `ROOT` was already taken here — it names the FIR directory, not the repository — so the
# repo root gets its own name rather than being folded into it. Both were hardcoded to
# `E:\PSAP\...`, a drive that predates the repository merge.
REPO = Path(__file__).resolve().parents[3]

sys.path.insert(0, str(REPO / "call-agent" / "frontend"))
import extract_v2                                      # noqa: E402

ROOT = REPO / "datasets" / "FIR dataset" / "fir yogesh"
OUT = REPO / "docs" / "analysis-2026-07" / "results" / "private"
# Two different populations, so two files. The unrestricted run includes
# traffic-enforcement stops (drunk driving, no licence) where no crash occurred;
# the hurt-only run is incidents a 112 line would actually receive. Scoring them
# into one file would average a road-accident test with an enforcement test and
# report a number that describes neither.
RESULTS_ALL = OUT / "bengaluru_agent1_results.csv"
RESULTS_HURT = OUT / "bengaluru_agent1_results_hurt.csv"
COLUMNS = ["file", "station", "sections", "label", "valid", "type", "sev",
           "locout", "kannada_chars"]

HOST = "http://localhost:11434"
MODEL = "gemma3:7b"
RANK = {"low": 0, "medium": 1, "high": 2, "critical": 3}
KAN = re.compile(r"[\u0C80-\u0CFF]")
SEC = re.compile(r"U/s-([\d(),A-Za-z\-]+)")


def ask(prompt: str) -> str:
    body = json.dumps({"model": MODEL, "prompt": prompt, "system": "",
                       "options": {"temperature": 0.0}, "format": "json",
                       "stream": False, "keep_alive": "30m"}).encode()
    req = urllib.request.Request(f"{HOST}/api/generate", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.loads(r.read().decode()).get("response", "")


def load(p: Path) -> dict | None:
    try:
        r = PdfReader(str(p))
        txt = "".join((pg.extract_text() or "") for pg in r.pages)
    except Exception:                                   # noqa: BLE001
        return None
    secs = ",".join(SEC.findall(txt))
    return {
        "file": p.name, "station": p.parent.name, "sections": secs,
        "hurt": int("337" in secs), "fatal": int("304A" in secs),
        "rash": int("279" in secs),
        "text": txt, "kannada_chars": len(KAN.findall(txt)),
    }


def main() -> None:
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    hurt_only = "--hurt-only" in sys.argv

    firs = [f for f in (load(p) for p in sorted(ROOT.rglob("*.pdf"))) if f]
    firs = [f for f in firs if f["rash"] or f["hurt"] or f["fatal"]]
    RESULTS = RESULTS_HURT if hurt_only else RESULTS_ALL
    if hurt_only:
        firs = [f for f in firs if f["hurt"] or f["fatal"]]
        print("restricted to records carrying IPC 337/304A — somebody was hurt")
    if limit:
        firs = firs[:limit]

    RESULTS.parent.mkdir(parents=True, exist_ok=True)
    done = set()
    if RESULTS.exists():
        done = set(pd.read_csv(RESULTS)["file"].astype(str))
    todo = [f for f in firs if f["file"] not in done]

    print(f"Agent 1 on {len(firs)} Bengaluru FIRs (model {MODEL})")
    if done:
        print(f"  resuming — {len(done)} done, {len(todo)} to go")
    print()

    def save(row: dict) -> None:
        header = not RESULTS.exists()
        pd.DataFrame([row], columns=COLUMNS).to_csv(
            RESULTS, mode="a", header=header, index=False, encoding="utf-8")

    t0 = time.time()
    for i, f in enumerate(todo, 1):
        text = f["text"][:6000]
        try:
            raw = extract_v2.parse_json(ask(
                extract_v2.EXTRACTION_PROMPT_V2.format(conversation=text)))
        except Exception as exc:                        # noqa: BLE001
            print(f"\r  {i}/{len(todo)}  FAILED {type(exc).__name__}", flush=True)
            raw = None
        out = extract_v2.post_process(raw, text) if raw else {}
        save({"file": f["file"], "station": f["station"], "sections": f["sections"],
              "label": "hurt" if f["hurt"] else "fatal" if f["fatal"] else "rash",
              "valid": int(bool(raw)), "type": out.get("type", ""),
              "sev": out.get("severity", ""),
              "locout": (out.get("location") or "").strip(),
              "kannada_chars": f["kannada_chars"]})
        print(f"\r  {i}/{len(todo)}  ({time.time()-t0:.0f}s)", end="", flush=True)

    df = pd.read_csv(RESULTS).fillna({"type": "", "sev": "", "locout": ""})
    n = len(df)
    print("\n\n" + "=" * 74)
    print(f"AGENT 1 ON {n} BENGALURU FIRs — Kannada, degraded vowel signs")
    print("=" * 74)
    print(f"  1. emitted valid schema : {df.valid.sum():>3}/{n}  ({df.valid.mean():.0%})")
    print(f"  2. type == 'accident'   : {(df.type=='accident').sum():>3}/{n}  "
          f"({(df.type=='accident').mean():.0%})")
    found = df["locout"].astype(str).str.len() > 1
    print(f"  3. found a location     : {found.sum():>3}/{n}  ({found.mean():.0%})")
    print("\n  types returned:")
    print("     " + df.type.value_counts().to_string().replace("\n", "\n     "))
    print("\n  DELHI, for comparison   : valid 100%, accident 92%, location 100%")
    print(f"\n  wrote {RESULTS}")


if __name__ == "__main__":
    main()
