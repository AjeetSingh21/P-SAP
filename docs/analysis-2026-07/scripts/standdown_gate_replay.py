"""What does the gate change do to the 158, without spending four hours to find out?

WHY A REPLAY AND NOT THE REAL TEST
----------------------------------
`bengaluru_standdown_test.py` is the real measurement and it takes about four hours: it
asks the local model to extract every one of the 158 FIRs before it ever reaches the
dispatch gate. That is the right thing to run, and this does not replace it.

But the change under measurement is in the GATE and in `_injured`, not in the model. So
the model's contribution can be held fixed — taken from the recorded run — and only the
parts that changed recomputed:

    type, severity, victims   <- read from the recorded CSV. The model's answers, unchanged.
    injured                   <- RECOMPUTED by `extract_v2._injured` over the FIR text.
    ambulance/police/fire     <- RECOMPUTED by the real `console/session.py::_units_for`.

That isolates the gate exactly, and it runs in seconds instead of four hours.

WHAT THIS IS NOT
----------------
1. **Not an end-to-end result.** It cannot catch a change that alters what the MODEL says,
   because the model is not run. Nothing in this commit touches the prompt or the model, so
   for this change that is sound; for a change to extraction it would be worthless.
2. **Not a substitute for the headline number.** `PROJECT_STATUS.md` must keep reporting
   48/158 as the last END-TO-END measurement until the four-hour run is repeated. This
   produces a *projected* number and must be labelled as one wherever it is quoted.
3. The ground-truth caveats of the original test all still apply: "no injury section was
   filed" is a proxy for "nobody was hurt", and a drunk-driving FIR is not a 112 call.

    call-agent\\.venv\\Scripts\\python.exe docs\\analysis-2026-07\\scripts\\standdown_gate_replay.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "call-agent" / "frontend"))
sys.path.insert(0, str(ROOT / "call-agent" / "console"))

import extract_v2                      # noqa: E402
import session as console_session      # noqa: E402

RESULTS = ROOT / "docs" / "analysis-2026-07" / "results" / "bengaluru_standdown_results.csv"
FIRS = ROOT / "datasets" / "FIR dataset" / "fir yogesh"

# The same 6000-character window the real test feeds the model, so `_injured` sees exactly
# the text the recorded run saw. A different window would measure a different thing.
TEXT_LIMIT = 6000


def fir_text(name: str, index: dict[str, Path]) -> str | None:
    p = index.get(name)
    if p is None:
        return None
    try:
        return "".join((pg.extract_text() or "") for pg in PdfReader(str(p)).pages)[:TEXT_LIMIT]
    except Exception:                                     # noqa: BLE001
        return None


def main() -> int:
    if not RESULTS.exists():
        print(f"  no recorded run at {RESULTS}")
        return 2

    df = pd.read_csv(RESULTS).fillna({"type": "", "sev": "", "locout": ""})
    index = {p.name: p for p in FIRS.rglob("*.pdf")}
    print(f"  recorded rows: {len(df)}     FIR pdfs on disk: {len(index)}")

    unread = 0
    rows = []
    for r in df.itertuples():
        text = fir_text(str(r.file), index)
        if text is None:
            unread += 1
            continue
        itype = str(r.type).lower()
        # `injured` is the ONLY model-derived field recomputed, because it is the only one
        # this change touches. Everything else is the recorded run's answer.
        injured = extract_v2._injured(text)
        ex = {"type": itype, "severity": str(r.sev).lower(), "victims": int(r.victims),
              "services": list(extract_v2._SERVICES_FOR_TYPE.get(itype, ())),
              "hazards": [], "injured": injured}
        units = console_session._units_for(ex)
        rows.append({"file": r.file, "type": itype, "victims": int(r.victims),
                     "injured_before": int(r.injured), "injured_after": injured,
                     "amb_before": int(r.ambulance), "amb_after": units["ambulance"]})

    if unread:
        print(f"  WARNING: {unread} recorded FIRs could not be re-read from disk and are "
              f"excluded. Any headline below is over the remainder, not the full 158.")
    out = pd.DataFrame(rows)
    n = len(out)
    if not n:
        print("  nothing to score")
        return 2

    before = int((out.amb_before == 0).sum())
    after = int((out.amb_after == 0).sum())

    print("\n" + "=" * 78)
    print("  PROJECTED stand-down on the recorded extractions (NOT an end-to-end run)")
    print("=" * 78)
    print(f"  ambulance withheld, as recorded : {before:>3}/{n}  ({before / n:.0%})")
    print(f"  ambulance withheld, replayed    : {after:>3}/{n}  ({after / n:.0%})")
    print(f"  false positives, as recorded    : {n - before:>3}")
    print(f"  false positives, replayed       : {n - after:>3}")

    print("\n  what `_injured` now says about these 158:")
    counts = out.injured_after.apply(
        lambda v: "None (cannot tell)" if v is None else f"{v} ").value_counts()
    for k, v in counts.items():
        print(f"    {str(k):22} {v:>4}")

    print("\n  Read this with the docstring. `None` means the system has no vocabulary for")
    print("  Kannada, so it cannot claim nobody is hurt and the ambulance goes. Any")
    print("  withholding that DISAPPEARS here was withholding on a signal that was never")
    print("  earned — `False` used to mean only 'no cue matched'.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
