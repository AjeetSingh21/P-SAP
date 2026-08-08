# Injury Gate Stand-Down Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Stop dispatching an ambulance to incidents where the system positively knows nobody is hurt, without withholding one wherever it merely cannot tell.

**Architecture:** Three layers, in dependency order. The word-boundary character class is extended to Kannada so negation works there at all. `_injured` becomes tri-state — `True` / `False` / `None`, where `None` means "no injury vocabulary exists for this script". The dispatch gate then withholds only on `False`, in both of the two files that carry it. Kannada cues are derived from IPC-labelled FIRs last, because they are only safe once the boundary class and the tri-state exist.

**Tech Stack:** Python 3.12, `re`, `pypdf` (already used by the stand-down test). Tests are plain scripts that print a verdict and exit non-zero — no pytest. Run with `call-agent/.venv/Scripts/python.exe`.

**Spec:** `docs/superpowers/specs/2026-08-08-injury-gate-standdown-design.md`

## Global Constraints

- **Under-triage is the error that kills.** Where the two directions conflict, choose the one that sends an ambulance. Every ambiguity in this plan resolves that way.
- **`None` means "cannot tell" and must never withhold.** Only an explicit `False` withholds.
- `medical` always dispatches an ambulance, regardless of `injured`.
- `crime` behaviour must not change at all.
- Both gate files change together: `call-agent/console/session.py` and `call-agent/frontend/streamlit_app.py`. They are mirrored by hand and `session.py`'s docstring says so.
- Do not modify `coverage-optimizer/build/`.
- Set `PYTHONIOENCODING=utf-8` on every command that prints Kannada or Devanagari — the Windows console default is cp1252 and raises `UnicodeEncodeError` on both.
- Run Python with `D:/PSAP/psap/call-agent/.venv/Scripts/python.exe`.
- Commit directly to `main`. Do not create a branch.
- House test style: module docstring explaining *why*, data constants at the top, `main() -> int`, `raise SystemExit(main())`, one `PASS`/`FAIL` line per check, a `fails` list, a final count.

---

### Task 1: Give Kannada word boundaries, and prove every cue can fire

**Files:**
- Modify: `call-agent/frontend/extract_v2.py:1171-1172`
- Create: `call-agent/mtp2_eval/cue_reachability_test.py`

**Interfaces:**
- Consumes: nothing.
- Produces: `_WORD_L` / `_WORD_R` covering Kannada. No API change.

**Why first:** adding Kannada cues before this would leave Kannada negation broken in both directions — "nobody is injured" readable as an injury, and a real injury falsely negated.

- [ ] **Step 1: Write the failing test**

Create `call-agent/mtp2_eval/cue_reachability_test.py`:

```python
"""Every injury cue must be able to fire, and every script in the table must have boundaries.

WHY THIS EXISTS
---------------
Three times in this repository a cue has been added that could never match:

  * `\\bनहीं\\b` never matched anything. "नहीं" ends in the anusvara ं (U+0902), category Mn,
    which is not alphanumeric, so there is no word boundary between it and the following
    space. HINDI NEGATION HAD NEVER WORKED, and every romanised negation in the list did,
    so the list looked complete.
  * `question_planner` had the identical bug on "दो" — a spoken "two" thrown away.
  * The Kannada block is absent from _WORD_L/_WORD_R, so for Kannada text every character
    reads as a non-word character and the boundary is vacuous.

A cue that cannot match itself is dead code that looks like coverage. This test makes that
impossible to reintroduce: it asserts the end-to-end property that a sentence containing an
injury cue is read as an injury.

    call-agent\\.venv\\Scripts\\python.exe call-agent\\mtp2_eval\\cue_reachability_test.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "frontend"))

import extract_v2 as e  # noqa: E402

# Scripts the boundary class must name, each with a negation AND a neighbouring letter of
# the SAME script to bury it in.
#
# The neighbour must match the script under test. Surrounding a Kannada negation with ASCII
# "x"/"y" passes whether or not the class covers Kannada -- the ASCII letters are in the
# class and stop the match by themselves, giving a test that is green before AND after the
# fix. The leak only shows when the neighbours are characters the class omits, which is
# exactly what a real Kannada FIR is made of. Verified before this plan was written: with
# Kannada neighbours _negation_present returns True (the negation matches inside a word)
# until the class is extended; with Devanagari neighbours it already returns False.
REQUIRED_IN_BOUNDARY = {
    "devanagari": ("नहीं", "द"),   # nahi, neighbour da
    "kannada": ("ಇಲ્ಲ", "ಗ"),      # illa ("not"), neighbour ka
}


def main() -> int:
    fails: list[str] = []

    print("=" * 78)
    print("  1. every injury cue, placed in a sentence, is read as an injury")
    print("=" * 78)
    dead = 0
    for cue in e._INJURY_CUES:
        got = e._injured(f"caller: {cue} ")
        if got is not True:
            dead += 1
            fails.append(f"cue never fires: {cue!r} -> _injured returned {got!r}")
    print(f"  {'PASS' if dead == 0 else 'FAIL'}  {len(e._INJURY_CUES)} cues checked, "
          f"{dead} could not fire")

    print("\n" + "=" * 78)
    print("  2. the negation boundary class names every script the cues use")
    print("=" * 78)
    for script, (neg, neighbour) in REQUIRED_IN_BOUNDARY.items():
        # A boundary class that omits this script treats its letters as non-word
        # characters, so the negation matches inside an unrelated word. The neighbours
        # must be of that same script -- see the note on REQUIRED_IN_BOUNDARY.
        inside_a_word = neighbour + neg + neighbour
        leaks = e._negation_present(neg, inside_a_word)
        ok = not leaks
        if not ok:
            fails.append(f"{script}: negation {neg!r} matched inside {inside_a_word!r} — "
                         f"the boundary class does not cover this script")
        print(f"  {'PASS' if ok else 'FAIL'}  {script:12} negation is word-anchored")

    print("\n" + "=" * 78)
    if fails:
        print(f"  {len(fails)} FAILURE(S)")
        for f in fails[:20]:
            print(f"    - {f}")
        return 1
    print("  All cue-reachability checks pass.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 2: Run it to verify check 2 fails**

```bash
PYTHONIOENCODING=utf-8 call-agent/.venv/Scripts/python.exe call-agent/mtp2_eval/cue_reachability_test.py
```

Expected: check 1 PASSes (existing cues are reachable), check 2 **FAILs for `kannada`** — the negation matches inside a word because the boundary class omits the Kannada block. Devanagari passes.

- [ ] **Step 3: Extend the boundary class**

Replace `extract_v2.py:1171-1172`:

```python
# The class must name EVERY script the cue table contains. A script it omits has no
# boundaries at all: every character in that script reads as a non-word character, so a
# negation matches anywhere, including inside an unrelated word.
#
# Devanagari (U+0900-U+097F) was added when `\bनहीं\b` was found never to match — the
# anusvara ं is category Mn and not alphanumeric, so Hindi negation had never worked.
# Kannada (U+0C80-U+0CFF) is here for the same reason and was found the same way: the
# ordinary suffixed negation ಗಾಯಗೊಂಡಿಲ್ಲ ("not injured") was not detected at all.
_WORD_L = r"(?<![0-9A-Za-zऀ-ॿಀ-೿])"
_WORD_R = r"(?![0-9A-Za-zऀ-ॿಀ-೿])"
```

- [ ] **Step 4: Run the test to verify it passes**

```bash
PYTHONIOENCODING=utf-8 call-agent/.venv/Scripts/python.exe call-agent/mtp2_eval/cue_reachability_test.py
```

Expected: both checks PASS, exit 0.

- [ ] **Step 5: Confirm nothing regressed in Hindi**

```bash
call-agent/.venv/Scripts/python.exe call-agent/mtp2_eval/hindi_call_test.py
```

Expected: 101/101 checks pass. This file encodes the `c6940c2` stabbing and is the direct regression guard for boundary changes.

- [ ] **Step 6: Commit**

```bash
git add call-agent/frontend/extract_v2.py call-agent/mtp2_eval/cue_reachability_test.py
git commit -m "Kannada had no word boundaries, so its negations matched anywhere"
```

---

### Task 2: Let `_injured` say "I cannot tell"

**Files:**
- Modify: `call-agent/frontend/extract_v2.py:777-781`
- Modify: `call-agent/mtp2_eval/cue_reachability_test.py` (add check 3)

**Interfaces:**
- Consumes: `_INJURY_CUES`, `_caller_speech` (both existing).
- Produces: `_injured(transcript) -> bool | None`; `_dominant_script(text) -> str`; `_CUE_SCRIPTS: frozenset[str]` (a module constant, not a function). Task 3 depends on `_injured` returning `None`.

- [ ] **Step 1: Write the failing check**

Append this third check to `cue_reachability_test.py`, immediately before the final `print("\n" + "=" * 78)` summary block:

```python
    print("\n" + "=" * 78)
    print("  3. a script with no cue vocabulary returns None, not False")
    print("=" * 78)
    # Kannada for "a man is injured". Until Kannada cues exist, _injured must report that
    # it CANNOT TELL — returning False here is what would withhold an ambulance from every
    # Kannada accident, which is c6940c2 in a third language.
    kannada_injury = "\u0cb5\u0ccd\u0caf\u0c95\u0ccd\u0ca4\u0cbf \u0c97\u0cbe\u0caf\u0c97\u0cca\u0c82\u0ca1\u0cbf\u0ca6\u0ccd\u0ca6\u0cbe\u0cb0\u0cc6"
    got = e._injured(f"caller: {kannada_injury}")
    ok = got is None
    if not ok:
        fails.append(f"Kannada text returned {got!r}; expected None (no cue vocabulary)")
    print(f"  {'PASS' if ok else 'FAIL'}  kannada -> {got!r}")

    english_clear = "caller: nobody is hurt, everyone is fine"
    got_en = e._injured(english_clear)
    ok_en = got_en is False
    if not ok_en:
        fails.append(f"English 'nobody is hurt' returned {got_en!r}; expected False")
    print(f"  {'PASS' if ok_en else 'FAIL'}  english no-injury -> {got_en!r}")
```

- [ ] **Step 2: Run it to verify check 3 fails**

```bash
PYTHONIOENCODING=utf-8 call-agent/.venv/Scripts/python.exe call-agent/mtp2_eval/cue_reachability_test.py
```

Expected: FAIL — `Kannada text returned False; expected None`.

- [ ] **Step 3: Add script detection**

Insert immediately above `def _injured` in `extract_v2.py` (currently line 777):

```python
# Unicode blocks for the scripts this file's cue tables are written in. A script absent
# from here is one `_injured` cannot read, which is a different state from "nobody is hurt"
# and must be reported differently — see `_injured`.
_SCRIPT_RANGES = {
    "devanagari": (0x0900, 0x097F),
    "kannada": (0x0C80, 0x0CFF),
}


def _dominant_script(text: str) -> str:
    """Which script supplies most of this text's letters. 'latin' when nothing else does.

    Romanised Hindi is Latin and is covered by the Latin cues, so Hinglish callers are
    unaffected by anything that keys off this.
    """
    counts: dict[str, int] = {}
    for ch in text:
        if ch.isascii():
            if ch.isalpha():
                counts["latin"] = counts.get("latin", 0) + 1
            continue
        o = ord(ch)
        for name, (lo, hi) in _SCRIPT_RANGES.items():
            if lo <= o <= hi:
                counts[name] = counts.get(name, 0) + 1
                break
    return max(counts, key=lambda k: counts[k]) if counts else "latin"


# The scripts `_INJURY_CUES` actually covers, computed once at import. A plain constant
# rather than a cached function: this file imports only json, re and SequenceMatcher, and
# one derived frozenset does not justify adding functools to that list.
_CUE_SCRIPTS = frozenset(_dominant_script(c) for c in _INJURY_CUES)
```

This must be placed **after** `_dominant_script` and after the `_INJURY_CUES` tuple (which ends at line 774), since it reads both at import time. Inserting the whole block immediately above `def _injured` satisfies both.

Do **not** reach for `functools.lru_cache` here — it is not imported in this file, and adding an import for one frozenset is not worth it.

- [ ] **Step 4: Make `_injured` tri-state**

Replace `_injured` (lines 777-781):

```python
def _injured(transcript: str) -> bool | None:
    """Did the CALLER report that somebody is hurt?

    True  — they reported an injury.
    False — we could read this text and they reported none.
    None  — this script has NO injury vocabulary in `_INJURY_CUES`, so nothing could have
            been detected. That is not the same as "nobody is hurt", and conflating the two
            is what makes a bare bool dangerous: the dispatch gate withholds an ambulance on
            False, and returning False for a language we cannot read would withhold one from
            every call in that language. Measured on 158 Kannada FIRs, where `injured` came
            back false on all of them and there was no way to tell whether that was a
            reading or a shrug.
    """
    t = _caller_speech(transcript).lower()
    if _dominant_script(t) not in _CUE_SCRIPTS:
        return None
    return any(_cue_present(c, t, _SEVERITY_FUZZY_THRESHOLD) and not _negated(t, c)
               for c in _INJURY_CUES)
```

- [ ] **Step 5: Run the test to verify it passes**

```bash
PYTHONIOENCODING=utf-8 call-agent/.venv/Scripts/python.exe call-agent/mtp2_eval/cue_reachability_test.py
```

Expected: all three checks PASS, exit 0.

- [ ] **Step 6: Confirm the suite still passes**

```bash
call-agent/.venv/Scripts/python.exe call-agent/run_tests.py
```

Expected: `All gates pass.` Nothing consumes the `None` yet, so behaviour is unchanged — `hurt = (victims > 0) if injured is None else bool(injured)` already treats `None` as the old fallback.

- [ ] **Step 7: Commit**

```bash
git add call-agent/frontend/extract_v2.py call-agent/mtp2_eval/cue_reachability_test.py
git commit -m "'Nobody is hurt' and 'I cannot read this language' were the same value"
```

---

### Task 3: The gate withholds only on positive knowledge

**Files:**
- Modify: `call-agent/console/session.py:167-171`
- Modify: `call-agent/frontend/streamlit_app.py:310-311`
- Create: `call-agent/mtp2_eval/standdown_gate_test.py`

**Interfaces:**
- Consumes: `_injured` returning `bool | None` from Task 2.
- Produces: no new names. Behaviour change only.

- [ ] **Step 1: Write the failing test**

Create `call-agent/mtp2_eval/standdown_gate_test.py`:

```python
"""Does the dispatcher stand down when it KNOWS nobody is hurt — and only then?

WHY THIS EXISTS
---------------
Measured 8 August 2026 on 158 Bengaluru FIRs in which nobody was hurt (IPC 279, no
337/338/304A): the system withheld an ambulance in 48. 110 crews would roll to a
drunk-driving checkpoint.

The cause was one short-circuit. `extract_v2` derives services from type and "accident"
carries "ambulance", so in

    n("ambulance", "ambulance" in services or itype == "medical" or hurt)

the `or` returned before `hurt` was ever read. The injury gate could only withhold from
`crime`. The crosstab had no exceptions: 110/110 accidents dispatched, 0/48 crimes did.

The fix must NOT become "accident and hurt". `injured` is None wherever the cue table has
no vocabulary for the caller's script, and treating that as "nobody is hurt" would withhold
an ambulance from every call in that language — which is `c6940c2` ("A stabbing in Hindi
reported no injury, so no ambulance went") in a third language.

So the table below is the whole specification, and the None row is the safety-critical one.

    call-agent\\.venv\\Scripts\\python.exe call-agent\\mtp2_eval\\standdown_gate_test.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "frontend"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "console"))

import session  # noqa: E402
import streamlit_app  # noqa: E402

# (name, type, injured, victims, expect_ambulance)
CASES = [
    ("accident, known uninjured  -> STAND DOWN", "accident", False, 0, False),
    ("accident, known uninjured, victims named", "accident", False, 2, False),
    ("accident, cannot tell      -> send",       "accident", None,  1, True),
    ("accident, cannot tell, no victims",        "accident", None,  0, True),
    ("accident, injured reported -> send",       "accident", True,  1, True),
    ("medical, known uninjured   -> send",       "medical",  False, 0, True),
    ("fire, known uninjured      -> STAND DOWN", "fire",     False, 0, False),
    ("fire, injured reported     -> send",       "fire",     True,  1, True),
    ("crime, injured reported    -> send",       "crime",    True,  1, True),
    ("crime, known uninjured     -> stand down", "crime",    False, 1, False),
]

SERVICES = {"fire": ["ambulance", "fire_truck"], "accident": ["ambulance", "police"],
            "crime": ["police"], "medical": ["ambulance"]}


def incident(itype: str, injured, victims: int) -> dict:
    """`injured=None` is set EXPLICITLY, not omitted — the gate must treat a present None
    and an absent key the same way, and only one of those is under test here."""
    return {"type": itype, "severity": "high", "victims": victims,
            "services": list(SERVICES[itype]), "hazards": [], "injured": injured}


def main() -> int:
    fails: list[str] = []

    print("=" * 78)
    print("  the decision table — None must NEVER withhold")
    print("=" * 78)
    for name, itype, injured, victims, want in CASES:
        got = session._units_for(incident(itype, injured, victims))["ambulance"]
        ok = (got > 0) == want
        if not ok:
            fails.append(f"{name}: ambulance={got}, wanted {'>=1' if want else '0'}")
        print(f"  {'PASS' if ok else 'FAIL'}  {name:44} ambulance={got}")

    print("\n" + "=" * 78)
    print("  the two mirrored gates agree")
    print("=" * 78)
    disagree = 0
    for name, itype, injured, victims, _ in CASES:
        ex = incident(itype, injured, victims)
        a = session._units_for(ex)["ambulance"]
        b = streamlit_app.rule_based_dispatch(ex)["ambulance"]
        if a != b:
            disagree += 1
            fails.append(f"{name}: session={a} streamlit={b}")
    print(f"  {'PASS' if disagree == 0 else 'FAIL'}  {len(CASES)} cases, "
          f"{disagree} disagreements between session.py and streamlit_app.py")

    print("\n" + "=" * 78)
    if fails:
        print(f"  {len(fails)} FAILURE(S)")
        for f in fails:
            print(f"    - {f}")
        return 1
    print(f"  All {len(CASES)} gate checks pass, and both gates agree.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 2: Run it to verify it fails**

```bash
PYTHONIOENCODING=utf-8 call-agent/.venv/Scripts/python.exe call-agent/mtp2_eval/standdown_gate_test.py
```

Expected: FAIL on the three `known uninjured -> STAND DOWN` rows for `accident` and `fire`, which currently dispatch. The `crime` and `medical` rows already pass.

If `import streamlit_app` fails outside Streamlit, report NEEDS_CONTEXT rather than working around it — `session.py`'s docstring says that module "cannot be imported outside Streamlit", and if that is still true the parity check needs a different mechanism and the controller must decide which.

- [ ] **Step 3: Change the gate in `session.py`**

Replace lines 167-171:

```python
    injured = ex.get("injured")
    hurt = (victims > 0) if injured is None else bool(injured)
    # POSITIVE knowledge that nobody is hurt. `injured is None` is the opposite — no injury
    # vocabulary for this script, nothing could have been detected — and must never withhold.
    known_uninjured = injured is not None and not bool(injured)
    fire_triggers = ("fire", "gas", "smoke", "explos", "burn", "fuel", "petrol", "diesel")
    return {
        # `"ambulance" in services` is derived from TYPE, so before this conjunct existed it
        # short-circuited `hurt` and the injury gate could only ever withhold from `crime`.
        # Measured: 110 of 158 no-injury FIRs got an ambulance anyway.
        "ambulance": n("ambulance", itype == "medical" or hurt
                       or ("ambulance" in services and not known_uninjured)),
        "police": n("pcr", "police" in services or itype == "crime"),
        "fire": n("fire_engine", itype == "fire"
                  or any(any(k in h for k in fire_triggers) for h in hazards)),
```

- [ ] **Step 4: Change the mirrored gate in `streamlit_app.py`**

Replace line 311:

```python
    known_uninjured = injured is not None and not bool(injured)
    ambulance = n("ambulance", itype == "medical" or hurt
                  or ("ambulance" in services and not known_uninjured))
```

`injured` and `hurt` are already in scope at `streamlit_app.py:70-71` of that function.

- [ ] **Step 5: Run the test to verify it passes**

```bash
PYTHONIOENCODING=utf-8 call-agent/.venv/Scripts/python.exe call-agent/mtp2_eval/standdown_gate_test.py
```

Expected: all 10 cases PASS, 0 disagreements, exit 0.

- [ ] **Step 6: Run the full suite**

```bash
call-agent/.venv/Scripts/python.exe call-agent/run_tests.py
```

Expected: `All gates pass.` Watch `pipeline_test` specifically — *"Stabbing — crime WITH a casualty"* must still dispatch an ambulance and *"Phone snatching, nobody hurt"* must still not.

- [ ] **Step 7: Register the new gates in the runner**

`call-agent/run_tests.py` currently declares nine gates. Add both new ones to `GATES`, after the `clarify_fold_test.py` entry:

```python
    ("cue_reachability_test.py", "every injury cue can fire, and every script has boundaries"),
    ("standdown_gate_test.py", "an ambulance is withheld only where nobody is KNOWN to be hurt"),
```

Then update the docstring, which was corrected twice for exactly this reason:
- `All nine are GATES:` becomes `All eleven are GATES:`
- add matching entries to the docstring's list, in the same position
- `The first seven finish in about twenty seconds` becomes `The first nine finish in about twenty seconds`

- [ ] **Step 8: Re-run and commit**

```bash
call-agent/.venv/Scripts/python.exe call-agent/run_tests.py
```

Expected: `All gates pass.`, eleven gates listed.

```bash
git add call-agent/console/session.py call-agent/frontend/streamlit_app.py call-agent/mtp2_eval/standdown_gate_test.py call-agent/run_tests.py
git commit -m "The injury gate could only ever withhold from a crime"
```

---

### Task 4: Derive Kannada injury cues from labelled FIRs

**Files:**
- Create: `docs/analysis-2026-07/scripts/derive_kannada_injury_cues.py`

**Interfaces:**
- Consumes: `datasets/FIR dataset/fir yogesh/**/*.pdf`, IPC sections as ground truth.
- Produces: a printed candidate cue list and a measured recall figure. Task 5 consumes the printed list. **This task writes no cue into `extract_v2.py`.**

**Ground truth:** 337 / 338 / 304A means someone was hurt; 279 without them means nobody was. Match sections as *patterns*, never bare substrings — Bengaluru writes 304A as `304(A))`, and a literal `"304A" in text` once reported 0% fatal on a set containing 11 deaths.

- [ ] **Step 1: Write the derivation script**

Create `docs/analysis-2026-07/scripts/derive_kannada_injury_cues.py`:

```python
"""Which Kannada words actually distinguish an injury FIR from a no-injury one?

WHY DERIVE RATHER THAN TRANSLATE
--------------------------------
`_INJURY_CUES` holds 60 entries: 25 Latin, 35 Devanagari, ZERO Kannada. On a Kannada call
`_injured` cannot fire, which is why it now returns None there rather than False.

Translating the English list would be faster and is the wrong tool. A mistranslated or
non-colloquial term fails SILENTLY and in the under-triage direction — it reads as "no
injury", the gate withholds an ambulance, and nothing in this repository could tell you it
happened. `c6940c2` is what that looks like when it ships.

IPC sections give ground truth for free: 337 (hurt), 338 (grievous hurt) and 304A (death by
negligence) mean somebody was injured; 279 alone means nobody was. So the discriminating
vocabulary can be MEASURED on real Bengaluru FIRs instead of guessed.

WHAT IS REPORTED, AND WHY IT IS RECALL
--------------------------------------
Precision and recall are not symmetric here. A false cue sends an ambulance that was not
needed. A missed cue WITHHOLDS one. So the headline is recall on a held-out set of injury
FIRs, and candidates are ranked to favour it.

Fitted on a training split and reported on a held-out split, because a cue list validated on
the FIRs that produced it measures nothing.

    python docs/analysis-2026-07/scripts/derive_kannada_injury_cues.py
"""
from __future__ import annotations

import re
import sys
from collections import Counter
from pathlib import Path

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[3]
FIRS = ROOT / "datasets" / "FIR dataset" / "fir yogesh"

SEC = re.compile(r"U/s-([\d(),A-Za-z\-]+)")
KAN_WORD = re.compile(r"[\u0c80-\u0cff]{3,}")

MIN_DF = 8          # a term in fewer FIRs than this cannot be measured reliably
TOP_N = 40          # candidates to print
TRAIN_FRAC = 0.7


def load(p: Path) -> dict | None:
    try:
        txt = "".join((pg.extract_text() or "") for pg in PdfReader(str(p)).pages)
    except Exception:                                     # noqa: BLE001
        return None
    secs = ",".join(SEC.findall(txt))
    hurt = bool(re.search(r"\b337", secs))
    grievous = bool(re.search(r"\b338", secs))
    fatal = bool(re.search(r"\b304\s*\(?\s*A", secs))
    rash = bool(re.search(r"\b279", secs))
    return {"file": p.name, "text": txt, "rash": rash,
            "any_injury": hurt or grievous or fatal}


def main() -> int:
    firs = [f for f in (load(p) for p in sorted(FIRS.rglob("*.pdf"))) if f]
    if not firs:
        print(f"  no FIRs found under {FIRS}")
        return 2

    inj = [f for f in firs if f["any_injury"]]
    non = [f for f in firs if f["rash"] and not f["any_injury"]]
    print(f"  injury FIRs   : {len(inj)}")
    print(f"  no-injury FIRs: {len(non)}")

    cut_i, cut_n = int(len(inj) * TRAIN_FRAC), int(len(non) * TRAIN_FRAC)
    tr_i, te_i = inj[:cut_i], inj[cut_i:]
    tr_n = non[:cut_n]
    print(f"  train: {len(tr_i)} injury / {len(tr_n)} no-injury")
    print(f"  held-out injury FIRs for recall: {len(te_i)}\n")

    def df(docs: list[dict]) -> Counter:
        c: Counter = Counter()
        for d in docs:
            for w in set(KAN_WORD.findall(d["text"])):
                c[w] += 1
        return c

    di, dn = df(tr_i), df(tr_n)
    rows = []
    for w, n_i in di.items():
        if n_i < MIN_DF:
            continue
        p_i = n_i / len(tr_i)
        p_n = dn.get(w, 0) / max(1, len(tr_n))
        rows.append((p_i - p_n, p_i, p_n, n_i, w))
    rows.sort(reverse=True)

    print(f"  {'lift':>6}{'in injury':>11}{'in no-inj':>11}   term")
    print("  " + "-" * 60)
    for lift, p_i, p_n, _n_i, w in rows[:TOP_N]:
        print(f"  {lift:>6.2f}{p_i:>11.2f}{p_n:>11.2f}   {w}")

    cues = [w for _l, _pi, _pn, _n, w in rows[:TOP_N]]
    hit = sum(1 for d in te_i if any(c in d["text"] for c in cues))
    print(f"\n  RECALL on {len(te_i)} held-out injury FIRs: {hit}/{len(te_i)} "
          f"({hit / max(1, len(te_i)):.0%})")
    print("\n  Recall is the safety number: a missed cue withholds an ambulance.")
    print("  Nothing is written to extract_v2.py — adopting these is a separate, reviewed step.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 2: Run it**

```bash
PYTHONIOENCODING=utf-8 call-agent/.venv/Scripts/python.exe docs/analysis-2026-07/scripts/derive_kannada_injury_cues.py
```

Expected: counts for both populations, a ranked table of Kannada terms, and a recall figure on held-out injury FIRs.

Record the full output in your report. **Do not tune `TOP_N` or `MIN_DF` to make recall look better** — report what the first honest run gives. If recall is below ~80%, say so plainly; the spec's stated fallback is to ship Tasks 1-3 and leave Kannada as `None`.

- [ ] **Step 3: Commit**

```bash
git add docs/analysis-2026-07/scripts/derive_kannada_injury_cues.py
git commit -m "Ask the FIRs which Kannada words mean somebody was hurt"
```

---

### Task 5: Adopt the cues and re-measure

**Files:**
- Modify: `call-agent/frontend/extract_v2.py:745-774` (the `_INJURY_CUES` tuple)
- Modify: `PROJECT_STATUS.md`

**Interfaces:**
- Consumes: the candidate list printed by Task 4, and its measured recall.

**Gate on proceeding:** if Task 4's held-out recall was below 80%, do **not** add the cues. Skip to Step 4 and document the outcome as "Kannada remains unreadable; stand-down unchanged". Adding weak cues converts an honest `None` into a confident, wrong `False`, and that withholds ambulances.

- [ ] **Step 1: Add the derived cues**

Append to the `_INJURY_CUES` tuple in `extract_v2.py`, after the Devanagari block, using the terms Task 4 printed:

```python
    # Kannada. DERIVED, not translated — from Bengaluru FIRs labelled by IPC section
    # (337/338/304A = someone was hurt), by
    # docs/analysis-2026-07/scripts/derive_kannada_injury_cues.py. Held-out recall is
    # recorded in that script's output and in PROJECT_STATUS.md.
    #
    # Before these existed `_injured` returned None for every Kannada call, because the
    # table had no Kannada at all and reporting False would have withheld an ambulance from
    # every Kannada accident. `cue_reachability_test.py` asserts each of these can fire.
    <the terms Task 4 printed, one per line, longest first>
```

Replace the final line with the actual terms. Longest first matters: `_exact_present` only anchors cues shorter than `_FUZZY_MIN_LEN` (6), so long terms match as plain substrings and short ones are word-anchored.

- [ ] **Step 2: Prove every new cue can fire**

```bash
PYTHONIOENCODING=utf-8 call-agent/.venv/Scripts/python.exe call-agent/mtp2_eval/cue_reachability_test.py
```

Expected: all checks PASS. Check 1 now covers the Kannada terms; any that cannot fire is a dead cue and must be removed rather than left in.

Check 3 will now **fail** — Kannada is no longer an unknown script, so `_injured` returns `True`/`False` there instead of `None`. That is the intended outcome of this task. Update check 3 to use a script that still has no vocabulary:

```python
    # Tamil — still no vocabulary, so the "cannot tell" path stays under test after Kannada
    # gained cues. If Tamil cues are ever added, move this to another unsupported script.
    unknown_script = "\u0b95\u0bbe\u0baf\u0bae\u0b9f\u0bc8\u0ba8\u0bcd\u0ba4\u0ba9\u0bb0\u0bcd"
    got = e._injured(f"caller: {unknown_script}")
```

- [ ] **Step 3: Re-run the stand-down test from a clean slate**

The test resumes from its results file, so the existing 158 rows must be moved aside or it will report the old numbers:

```bash
mv docs/analysis-2026-07/results/private/bengaluru_standdown_results.csv docs/analysis-2026-07/results/private/bengaluru_standdown_results.pre-gate-fix.csv
```

Ollama must be serving with `gemma3:7b` and the machine needs ~2 GB free. Then:

```bash
PYTHONIOENCODING=utf-8 call-agent/.venv/Scripts/python.exe docs/analysis-2026-07/scripts/bengaluru_standdown_test.py 0
```

This takes about four hours. It saves after every record and resumes, so an interruption costs one record. Report the headline line verbatim.

- [ ] **Step 4: Record the result in `PROJECT_STATUS.md`**

Add a section stating: the measured before (48/158, 30%, 110 false positives) and after; that the mechanism was a short-circuit making the injury gate unreachable for `accident`, `fire` and `medical`; that `_injured` is now tri-state and `None` never withholds; and — if the cues were not adopted — that Kannada remains unreadable and the number is unchanged, with the reason.

Follow the house convention: superseded wording is corrected beside itself in italics, never deleted.

- [ ] **Step 5: Run the full suite**

```bash
call-agent/.venv/Scripts/python.exe call-agent/run_tests.py
```

Expected: `All gates pass.`, eleven gates.

- [ ] **Step 6: Commit**

```bash
git add call-agent/frontend/extract_v2.py call-agent/mtp2_eval/cue_reachability_test.py PROJECT_STATUS.md
git commit -m "Kannada can finally say that somebody was hurt"
```

---

## Self-Review

**Spec coverage:**

| Spec requirement | Task |
|---|---|
| Tri-state `_injured` (True/False/None) | Task 2, Steps 3-4 |
| Script detection over caller speech | Task 2, Step 3 |
| Gate withholds only on positive `False` | Task 3, Steps 3-4 |
| Both mirrored files change together | Task 3, Steps 3-4; parity asserted in its test |
| `medical` always sends; `crime` unchanged | Task 3, decision table rows 6, 9, 10 |
| Kannada cues derived, not translated | Task 4 |
| Held-out recall reported | Task 4, Step 2 |
| `_WORD_L`/`_WORD_R` extended to Kannada | Task 1, Step 3 |
| Cue self-match invariant | Task 1, Step 1 (check 1) |
| Gate parity assertion | Task 3, Step 1 (second block) |
| Regression guards unmoved | Task 1 Step 5, Task 3 Step 6, Task 5 Step 5 |
| Stand-down re-run from clean slate | Task 5, Step 3 |
| Casualty-count bug explicitly out of scope | not implemented — correct, the spec excludes it |

No gaps.

**Placeholder scan:** one intentional substitution — Task 5 Step 1 says `<the terms Task 4 printed>`, because those terms are the *output* of Task 4 and cannot be known when the plan is written. Every other step carries literal code.

**Type consistency:** `_injured -> bool | None`, `_dominant_script -> str`, `_cue_scripts -> frozenset[str]`, and `known_uninjured: bool` are used identically in Tasks 2, 3 and 5. `_negation_present(word, text) -> bool` is pre-existing and used unchanged in Task 1's test.

**Ordering is load-bearing:** Task 1 before Task 5 (cues added before boundaries exist would have broken negation); Task 2 before Task 3 (the gate reads the tri-state); Task 4 before Task 5 (cannot adopt what has not been measured). Task 3 is safe to land before any Kannada cue exists — Kannada resolves to `None`, which sends, exactly as today.
