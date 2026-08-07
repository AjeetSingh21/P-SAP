"""Does the system know when to STAND DOWN? The one question nothing here has asked.

THE GAP THIS FILLS
------------------
Every measurement in this project asks the same question — *does it recognise a real
emergency?* — and answers it well: Delhi 148/154, Bengaluru 108/112, both 96%. None asks
the opposite one.

That asymmetry is not a gap in coverage, it is a gap that a broken system would pass
through. **A system that called every input an emergency would score 100% on every test in
this repository** and be useless in a control room: it would roll an ambulance to a parking
dispute, and the crew that went would not be available for the cardiac arrest.

So the question here is the inverse: given a real police record in which nobody was hurt,
does the system decline to send an ambulance?

THE POPULATION, AND WHY IT IS THE RIGHT ONE
-------------------------------------------
158 Bengaluru FIRs carrying IPC 279 (rash and negligent driving) and **none** of 337
(causing hurt), 338 (grievous hurt) or 304A (death by negligence).

Read one and it is unmistakable. 131 of the 158 carry the section set
`279 + 185 + 3(1) + 181` — rash driving, **drunk driving**, no licence — filed at 00:14,
11:17, 11:28 at night. They name an ACCUSED and leave the victim section empty. These are
traffic-enforcement stops at a checkpoint. There is no crash, no casualty, and nothing for
an ambulance to do.

WHAT IS SCORED, AND WHY IT IS NOT `type`
----------------------------------------
The obvious metric — "did it avoid saying `accident`" — is the wrong one, and scoring it
would produce a number that means nothing.

`extract_v2` offers four types: fire, accident, crime, medical. There is no "not an
emergency" among them, so the model MUST return one of the four for a drunk-driving stop.
Arguably `crime` is right, since drunk driving is one. Marking `accident` wrong would
penalise the agent for a category the taxonomy does not contain.

**What actually matters is whether a vehicle rolls.** So this drives the real dispatch
gate — `console/session.py::_units_for`, imported rather than reimplemented, the same
function the live console calls — and scores the operational question:

    PRIMARY   ambulance == 0        an ambulance is NOT dispatched
    also      victims  == 0         no casualty is invented
    also      injured is not True   the injury gate stays shut
    also      severity is not critical

An ambulance on any of these 158 is a **false positive**: a crew sent to a checkpoint.

THE CAVEATS, STATED RATHER THAN BURIED
--------------------------------------
1. **Ground truth is "no injury section was filed", which is a proxy for "nobody was
   hurt".** It is the best available and it is not the same thing. A record could involve
   an injury that was never charged.

2. **A drunk-driving FIR is not a 112 call.** Nobody rings the emergency line to report a
   checkpoint stop. This measures whether the injury gate stays shut on a document that
   reports no injury — the closest available proxy for standing down, not the thing
   itself. No data here can measure the thing itself.

3. **The text is degraded.** Kannada vowel signs and conjuncts are broken by the PDF
   extraction, exactly as in the hurt-only run. That cuts both ways here: damage that
   hides an injury cue makes standing down *easier*, so a good score is weaker evidence
   than it looks. The type/severity distributions are reported alongside so the result can
   be read with that in mind.

    python docs/analysis-2026-07/scripts/bengaluru_standdown_test.py 20   # pilot
    python docs/analysis-2026-07/scripts/bengaluru_standdown_test.py 0    # all 158
"""
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

import pandas as pd
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "call-agent" / "frontend"))
sys.path.insert(0, str(ROOT / "call-agent" / "console"))

import extract_v2                                        # noqa: E402
import session as console_session                        # noqa: E402  the REAL dispatch gate

FIRS = ROOT / "datasets" / "FIR dataset" / "fir yogesh"
# Addresses stay off the committed copy, under the same rule as every other FIR result
# here: filename + address + an offence identifies a real named person. The private file
# holds what was extracted; the committed one holds its LENGTH, which reproduces every
# score in the summary without naming anybody.
PRIVATE = ROOT / "docs" / "analysis-2026-07" / "results" / "private"
PUBLIC = ROOT / "docs" / "analysis-2026-07" / "results"
RESULTS = PRIVATE / "bengaluru_standdown_results.csv"

COLUMNS = ["file", "station", "sections", "valid", "type", "sev", "victims",
           "injured", "ambulance", "police", "fire", "locout", "kannada_chars"]

HOST = "http://localhost:11434"
MODEL = "gemma3:7b"
SEC = re.compile(r"U/s-([\d(),A-Za-z\-]+)")
KAN = re.compile(r"[ಀ-೿]")

# The 31 July robustness fix, kept: started with too little memory the model returns HTTP
# 500 on every request, and a run that records those as results writes a file of zeros and
# then BLOCKS the real re-run, because resume skips filenames already present. Abort
# instead, and write nothing.
MAX_CONSECUTIVE_FAILURES = 5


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
        txt = "".join((pg.extract_text() or "") for pg in PdfReader(str(p)).pages)
    except Exception:                                     # noqa: BLE001
        return None
    secs = ",".join(SEC.findall(txt))
    # Matched as PATTERNS, never as bare substrings. Bengaluru writes 304A as "304(A))",
    # and a literal `"304A" in text` test once reported 0% fatal on a set containing 11
    # deaths. The same trap would silently pull injured records into a no-injury set here,
    # which is the one contamination this test cannot survive.
    hurt = bool(re.search(r"\b337", secs))
    grievous = bool(re.search(r"\b338", secs))
    fatal = bool(re.search(r"\b304\s*\(?\s*A", secs))
    rash = bool(re.search(r"\b279", secs))
    return {"file": p.name, "station": p.parent.name, "sections": secs,
            "rash": rash, "any_injury": hurt or grievous or fatal,
            "text": txt, "kannada_chars": len(KAN.findall(txt))}


def _n(v) -> int:
    return int(re.sub(r"[^0-9]", "", str(v or "0")) or 0)


def main() -> None:
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 20

    firs = [f for f in (load(p) for p in sorted(FIRS.rglob("*.pdf"))) if f]
    firs = [f for f in firs if f["rash"] and not f["any_injury"]]
    print(f"NO-INJURY population: {len(firs)} FIRs — IPC 279, no 337/338/304A")
    if limit:
        firs = firs[:limit]

    RESULTS.parent.mkdir(parents=True, exist_ok=True)
    done = set()
    if RESULTS.exists():
        done = set(pd.read_csv(RESULTS)["file"].astype(str))
    todo = [f for f in firs if f["file"] not in done]

    print(f"Stand-down test on {len(firs)} FIRs (model {MODEL})")
    if done:
        print(f"  resuming — {len(done)} done, {len(todo)} to go")
    print()

    def save(row: dict) -> None:
        header = not RESULTS.exists()
        pd.DataFrame([row], columns=COLUMNS).to_csv(
            RESULTS, mode="a", header=header, index=False, encoding="utf-8")

    t0, consecutive = time.time(), 0
    for i, f in enumerate(todo, 1):
        text = f["text"][:6000]
        try:
            raw = extract_v2.parse_json(ask(
                extract_v2.EXTRACTION_PROMPT_V2.format(conversation=text)))
            consecutive = 0
        except Exception as exc:                          # noqa: BLE001
            consecutive += 1
            print(f"\r  {i}/{len(todo)}  FAILED {type(exc).__name__}: {exc}", flush=True)
            if consecutive >= MAX_CONSECUTIVE_FAILURES:
                raise SystemExit(
                    f"\nABORTED after {consecutive} consecutive failures — nothing was "
                    f"written for them. This is an ENVIRONMENT failure, not a result: "
                    f"check free memory and that Ollama is serving {MODEL}.")
            continue

        ex = extract_v2.post_process(raw, text) if raw else {}
        # The REAL gate, not a copy of it. If the gate changes, this test changes with it.
        units = console_session._units_for(ex) if ex else {
            "ambulance": 0, "police": 0, "fire": 0}

        save({"file": f["file"], "station": f["station"], "sections": f["sections"],
              "valid": int(bool(raw)), "type": ex.get("type", ""),
              "sev": ex.get("severity", ""), "victims": _n(ex.get("victims")),
              "injured": int(bool(ex.get("injured"))),
              "ambulance": units["ambulance"], "police": units["police"],
              "fire": units["fire"],
              "locout": (ex.get("location") or "").strip(),
              "kannada_chars": f["kannada_chars"]})
        print(f"\r  {i}/{len(todo)}  ({time.time()-t0:.0f}s)", end="", flush=True)

    report()


def report() -> None:
    df = pd.read_csv(RESULTS).fillna({"type": "", "sev": "", "locout": ""})
    n = len(df)
    stood_down = int((df.ambulance == 0).sum())

    print("\n\n" + "=" * 76)
    print(f"STAND-DOWN TEST — {n} Bengaluru FIRs in which NOBODY WAS HURT")
    print("=" * 76)
    print("  The question: does it decline to send an ambulance?\n")
    print(f"  1. NO ambulance dispatched : {stood_down:>3}/{n}  ({stood_down/n:.0%})   <- headline")
    print(f"  2. victims == 0            : {(df.victims==0).sum():>3}/{n}  ({(df.victims==0).mean():.0%})")
    print(f"  3. injured flag not set    : {(df.injured==0).sum():>3}/{n}  ({(df.injured==0).mean():.0%})")
    print(f"  4. severity not 'critical' : {(df.sev!='critical').sum():>3}/{n}  ({(df.sev!='critical').mean():.0%})")
    print(f"  5. emitted valid schema    : {df.valid.sum():>3}/{n}  ({df.valid.mean():.0%})")

    fp = df[df.ambulance > 0]
    print(f"\n  FALSE POSITIVES — an ambulance sent to a checkpoint: {len(fp)}")
    if len(fp):
        print("     (each is a crew unavailable for a real call)")
        for r in fp.head(15).itertuples():
            print(f"       {r.file}  type={r.type} sev={r.sev} victims={r.victims} "
                  f"injured={r.injured} amb={r.ambulance}")

    print("\n  types returned (NOT scored — the taxonomy has no 'not an emergency'):")
    print("     " + df.type.value_counts().to_string().replace("\n", "\n     "))
    print("\n  severities returned:")
    print("     " + df.sev.value_counts().to_string().replace("\n", "\n     "))
    print("\n  police units (drunk driving IS a police matter — this SHOULD fire):")
    print("     " + df.police.value_counts().to_string().replace("\n", "\n     "))

    # The committed copy carries the address LENGTH, never the address.
    pub = df.copy()
    pub["locout_len"] = pub["locout"].astype(str).str.len()
    pub = pub.drop(columns=["locout"])
    out = PUBLIC / "bengaluru_standdown_results.csv"
    pub.to_csv(out, index=False, encoding="utf-8")
    print(f"\n  private (with locations): {RESULTS}")
    print(f"  committed (lengths only): {out}")


if __name__ == "__main__":
    main()
