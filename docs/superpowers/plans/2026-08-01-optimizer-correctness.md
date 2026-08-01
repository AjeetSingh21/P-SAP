# Optimizer Correctness Pass — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make every claim the coverage optimizer makes match what it actually computed, and add a guard so results can never again be silently stale.

**Architecture:** A small provenance module fingerprints the files each step reads and writes, embedding the record in that step's results JSON; a checker reports any result whose inputs have moved. Around it sit a claims audit of all eight steps and repairs to what the audit finds. No model, algorithm, or accuracy behaviour changes.

**Tech Stack:** Python 3, standard library only for the new code (`hashlib`, `json`, `datetime`, `pathlib`). Existing steps use pandas, numpy, PuLP. No new dependencies.

## Global Constraints

- **Delhi only.** No Bengaluru work in this plan.
- **Correctness pass, not an accuracy pass.** Do not change models, solvers, thresholds, or any computed quantity except where the audit proves a claim wrong. If an accuracy problem surfaces, write it down and leave it alone.
- **No test framework exists in this repository.** Checks are standalone scripts that print a plain verdict, matching `call-agent/mtp2_eval/stress_test.py` (prints `28/28`) and `cue_safety.py` (prints `PASS`). Do not add pytest.
- **Repository root is `E:/PSAP`.** The optimizer package is `E:/PSAP/coverage-optimizer/`. `config.py` exposes `C.ROOT`, `C.PKG`, `C.BUILD`, `C.FIGURES`, `C.STATIONS_XLSX`, `C.DISPATCH_XLSX`, `C.CRASHES_XLSX`.
- **Fingerprint format:** first **12** hexadecimal characters of the file's SHA-256. Used everywhere; never lengthen or shorten it in one place only.
- **Provenance verdict names:** exactly `CURRENT`, `STALE`, `UNSTAMPED`, `MISSING_INPUT`.
- **The guard never repairs.** It must not re-run a step and must not delete a file. It reports and exits.
- **Solver:** when re-running steps 5 and 6, use the default CBC solver. `--solver highs` accumulates memory across the fleet sweep and gets the run killed on this 7.4 GB machine.
- **Correction convention:** when a published number changes, call out the superseded value rather than quietly replacing it.

---

## Deviation from the spec, decided during planning

The spec put re-running steps 1–6 out of scope (step 2 fetches from OpenStreetMap), but also required the checker to report nothing `UNSTAMPED`. Those conflict: a step that is not re-run never acquires a stamp.

**Resolution: re-run all eight steps, offline.** `step2_fetch_hospitals.py:107-112` already returns early from a cached `hospitals.csv` unless `--refresh` is passed, so a full run touches the network only if someone asks it to. The spec's concern was network reproducibility, and the cache removes it.

The alternative — backfilling stamps onto existing results — was rejected. It would assert that today's inputs produced results written two weeks ago, which is exactly the fact nobody knows. That launders missing information into apparent provenance, the failure the guard exists to prevent.

---

## Findings this plan must fix

Four are known before starting. The audit in Task 3 is expected to add more.

| # | Finding | Fixed by |
|---|---|---|
| 1 | `step8_queueing.py` validates an Erlang-C queue-wait prediction (0.2 min) against `calibration.json`'s 6.2-minute call-processing delay, reports `relative_error: 0.968`, and blames two things that are not the cause | Task 5 |
| 2 | Step 8 reports its reallocation benefit as "100% reduction" of a 0.2-minute wait, moving 132 of 817 units | Task 5 |
| 3 | `real_fleet_results.json` and `queueing_results.json` were written 12 July; every input step 7 reads was regenerated 26 July | Tasks 6, 7 |
| 4 | **`build/alloc_static.npy` and `build/spatial_stability.json` have no producer anywhere in the repository — and `call-agent/frontend/fleet_dispatcher.py:200` loads `alloc_static.npy` at runtime** | Task 4 |

Finding 4 is the serious one and was found during planning. A clean checkout that runs all eight steps does **not** produce `alloc_static.npy`, so the live demo fails. `spatial_stability.json` is a superseded duplicate: its `mean_hour_to_hour_correlation` (0.6818577016112073) is byte-identical to `relocation_diagnosis.json`'s `mean_hour_correlation`, but it also carries `zones_always_in_top20: 2`, which step 6 no longer computes and which `coverage-optimizer/README.md:156` quotes.

---

## File Structure

**Created**

| File | Responsibility |
|---|---|
| `coverage-optimizer/provenance.py` | Fingerprint files; attach a provenance block to a results JSON; verify one. Nothing else. |
| `coverage-optimizer/check_build.py` | Walk `build/*.json`, print one verdict per result, exit non-zero if any is not `CURRENT`. Presentation only. |
| `coverage-optimizer/provenance_test.py` | Six standalone checks of the guard, on temporary files. Prints `N/6 PASS`. |

**Modified**

| File | Change |
|---|---|
| `coverage-optimizer/step1_build_demand.py` | Attach provenance at end of `main()` |
| `coverage-optimizer/step2_fetch_hospitals.py` | Write summary + attach on the cached path too |
| `coverage-optimizer/step3_traveltime.py` | Attach at end of `main()` (its JSON is written mid-run) |
| `coverage-optimizer/step4_coverage_map.py` | Wrap the top-level list in an object; attach |
| `coverage-optimizer/step5_optimize.py` | Save `alloc_static.npy`; attach |
| `coverage-optimizer/step6_why_relocation_fails.py` | Add `zones_always_in_top20`; attach |
| `coverage-optimizer/step7_real_fleet.py` | Attach |
| `coverage-optimizer/step8_queueing.py` | Repair validation block and reallocation headline; attach |
| `coverage-optimizer/README.md` | Repairs; document steps 7–8; cite `relocation_diagnosis.json` |
| `docs/analysis-2026-07/FINDINGS.md` | New numbered section holding the audit |
| `PROJECT_STATUS.md` | Only if the audit or re-run changes a published number |

**Deleted**

- `coverage-optimizer/build/spatial_stability.json` — superseded by `relocation_diagnosis.json` (Task 4)

---

## Task 1: The provenance module

**Files:**
- Create: `coverage-optimizer/provenance.py`
- Test: `coverage-optimizer/provenance_test.py`

**Interfaces:**
- Consumes: nothing.
- Produces: `fingerprint(path) -> str | None`; `attach(results_path, step, inputs, outputs, root) -> dict`; `verify(results_path, root) -> dict` returning keys `file`, `step`, `verdict`, `ok`, `total`, `reasons`; module constants `CURRENT`, `STALE`, `UNSTAMPED`, `MISSING_INPUT`, `BLOCK_KEY = "provenance"`, `FINGERPRINT_CHARS = 12`.

- [ ] **Step 1: Write the failing test**

Create `coverage-optimizer/provenance_test.py`:

```python
"""Six checks on the provenance guard. No test framework — prints a verdict.

    python coverage-optimizer/provenance_test.py

Runs entirely on temporary files, so it can never touch build/.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import provenance as P


def scenario(root: Path) -> Path:
    """A results file with one input and one output, freshly stamped."""
    (root / "input.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    (root / "matrix.npy").write_text("pretend-binary", encoding="utf-8")
    results = root / "results.json"
    results.write_text(json.dumps({"answer": 42}), encoding="utf-8")
    P.attach(results, "stepX", [root / "input.csv"], [root / "matrix.npy"], root)
    return results


def main() -> None:
    checks: list[tuple[str, bool, str]] = []

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)

        # 1 — a fresh stamp reads CURRENT
        r = scenario(root)
        v = P.verify(r, root)
        checks.append(("fresh stamp reads CURRENT",
                       v["verdict"] == P.CURRENT, v["verdict"]))

        # 2 — changed input contents read STALE, and name the file
        (root / "input.csv").write_text("a,b\n9,9\n", encoding="utf-8")
        v = P.verify(r, root)
        ok = v["verdict"] == P.STALE and any("input.csv" in s for s in v["reasons"])
        checks.append(("changed input reads STALE and names it",
                       ok, f'{v["verdict"]} {v["reasons"]}'))

        # 3 — a deleted input reads MISSING_INPUT
        (root / "input.csv").unlink()
        v = P.verify(r, root)
        checks.append(("deleted input reads MISSING_INPUT",
                       v["verdict"] == P.MISSING_INPUT, v["verdict"]))

        # 4 — a results file with no block reads UNSTAMPED
        bare = root / "bare.json"
        bare.write_text(json.dumps({"answer": 1}), encoding="utf-8")
        v = P.verify(bare, root)
        checks.append(("no block reads UNSTAMPED",
                       v["verdict"] == P.UNSTAMPED, v["verdict"]))

        # 5 — a deleted OUTPUT is reported, not silently passed
        r = scenario(root)
        (root / "matrix.npy").unlink()
        v = P.verify(r, root)
        ok = v["verdict"] == P.STALE and any("matrix.npy" in s for s in v["reasons"])
        checks.append(("deleted output is reported",
                       ok, f'{v["verdict"]} {v["reasons"]}'))

        # 6 — THE CASE THAT PROVES THE DESIGN.
        # Move the input's timestamp without changing a byte of it. A date-based
        # guard calls this STALE and cries wolf; a fingerprint guard calls it
        # CURRENT. Comparing dates is exactly what hid the two build generations.
        r = scenario(root)
        later = time.time() + 120
        os.utime(root / "input.csv", (later, later))
        v = P.verify(r, root)
        checks.append(("touched-but-unchanged input stays CURRENT",
                       v["verdict"] == P.CURRENT, v["verdict"]))

    print("provenance guard\n")
    passed = 0
    for name, ok, detail in checks:
        passed += ok
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}"
              + ("" if ok else f"   -> got {detail}"))
    print(f"\n  {passed}/{len(checks)} PASS")
    sys.exit(0 if passed == len(checks) else 1)


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Run it to make sure it fails**

Run: `python coverage-optimizer/provenance_test.py`

Expected: `ModuleNotFoundError: No module named 'provenance'`

- [ ] **Step 3: Write the module**

Create `coverage-optimizer/provenance.py`:

```python
"""Record which inputs produced a result, and check whether they still match.

WHY THIS EXISTS
---------------
On 1 August 2026 build/ held results from two generations: steps 1-6 written on
26 July, steps 7-8 on 12 July, with step 7 reading three files that had been
regenerated in between. Those results may well have been correct — nothing
recorded which inputs produced them, so there was no way to tell without
re-running.

FINGERPRINTS, NOT TIMESTAMPS. Copying a file changes its date but not its
contents; editing changes both. A date says when a file was touched. A
fingerprint says whether it is the same file. Dates are what made the two
generations indistinguishable on inspection.

This module reports. It never re-runs a step and never deletes a file.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

FINGERPRINT_CHARS = 12
BLOCK_KEY = "provenance"

CURRENT = "CURRENT"
STALE = "STALE"
UNSTAMPED = "UNSTAMPED"
MISSING_INPUT = "MISSING_INPUT"


def fingerprint(path) -> str | None:
    """First 12 hex characters of the file's SHA-256, or None if it is not there."""
    p = Path(path)
    if not p.is_file():
        return None
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:FINGERPRINT_CHARS]


def _rel(path, root) -> str:
    """Path relative to the repository root, so stamps survive being moved."""
    p, r = Path(path).resolve(), Path(root).resolve()
    try:
        return p.relative_to(r).as_posix()
    except ValueError:
        return p.as_posix()


def _describe(paths, root) -> dict:
    out: dict[str, dict] = {}
    for path in paths:
        p = Path(path)
        out[_rel(p, root)] = {
            "sha256_12": fingerprint(p),
            "bytes": p.stat().st_size if p.is_file() else None,
        }
    return out


def attach(results_path, step, inputs, outputs, root) -> dict:
    """Add a provenance block to a results file that has already been written.

    Call this as the LAST action of a step, once every output exists. Step 3
    writes its results file part-way through its run; stamping there would
    fingerprint outputs that had not been created yet.

    `outputs` lists the OTHER files the step wrote. A results file cannot
    fingerprint itself, so it carries the manifest for the rest of that step's
    output — which is how .npy matrices and .csv tables are covered without
    inventing sidecar files.
    """
    results_path = Path(results_path)
    data = json.loads(results_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise TypeError(
            f"{results_path.name} holds a {type(data).__name__}, not an object. "
            f"A provenance block needs a JSON object — give the step a top-level "
            f"key first (step4_coverage_map.py shows the pattern)."
        )
    block = {
        "step": step,
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "inputs": _describe(inputs, root),
        "outputs": _describe(outputs, root),
    }
    data[BLOCK_KEY] = block
    results_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return block


def verify(results_path, root) -> dict:
    """Compare a results file's recorded inputs and outputs against disk.

    Verdict precedence, strongest signal first: a missing input beats a changed
    one, and either beats a problem with an output. UNSTAMPED is returned when
    there is no block at all — that is "we do not know", which is never the same
    as "fine", and treating it as fine is what let a two-week-old result sit
    beside fresh ones looking identical.
    """
    results_path = Path(results_path)
    report = {"file": results_path.name, "step": "-", "verdict": UNSTAMPED,
              "ok": 0, "total": 0, "reasons": []}

    try:
        data = json.loads(results_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        report["reasons"].append(f"unreadable: {exc}")
        return report

    block = data.get(BLOCK_KEY) if isinstance(data, dict) else None
    if not block:
        return report

    report["step"] = block.get("step", "-")
    recorded = dict(block.get("inputs", {}))
    report["total"] = len(recorded)

    missing, changed = [], []
    for name, meta in recorded.items():
        actual = fingerprint(Path(root) / name)
        if actual is None:
            missing.append(name)
        elif actual != meta.get("sha256_12"):
            changed.append(name)
    report["ok"] = report["total"] - len(missing) - len(changed)

    out_missing, out_changed = [], []
    for name, meta in dict(block.get("outputs", {})).items():
        actual = fingerprint(Path(root) / name)
        if actual is None:
            out_missing.append(name)
        elif actual != meta.get("sha256_12"):
            out_changed.append(name)

    if missing:
        report["verdict"] = MISSING_INPUT
        report["reasons"] = [f"input missing: {n}" for n in missing]
    elif changed:
        report["verdict"] = STALE
        report["reasons"] = [f"input changed: {n}" for n in changed]
    elif out_missing or out_changed:
        report["verdict"] = STALE
        report["reasons"] = ([f"output missing: {n}" for n in out_missing]
                             + [f"output changed: {n}" for n in out_changed])
    else:
        report["verdict"] = CURRENT
    return report
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `python coverage-optimizer/provenance_test.py`

Expected: six `[PASS]` lines and `6/6 PASS`, exit status 0.

- [ ] **Step 5: Commit**

```bash
git add coverage-optimizer/provenance.py coverage-optimizer/provenance_test.py
git commit -m "Record which inputs produced a result, by fingerprint not by date"
```

---

## Task 2: The build checker

**Files:**
- Create: `coverage-optimizer/check_build.py`

**Interfaces:**
- Consumes: `provenance.verify`, `provenance.CURRENT`, `config.BUILD`, `config.ROOT` from Task 1.
- Produces: a command-line check. No importable API.

- [ ] **Step 1: Write the checker**

Create `coverage-optimizer/check_build.py`:

```python
"""Report whether each result in build/ still matches the inputs that produced it.

    python coverage-optimizer/check_build.py

Exit status is 0 only when every result reads CURRENT, so this can gate a commit
later if that is ever wanted. It reports and stops — it never re-runs a step and
never deletes anything. Deciding what to do about a stale result is a person's
job.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import config as C
import provenance as P

NAME_W = 30


def main() -> None:
    results = sorted(C.BUILD.glob("*.json"))
    if not results:
        sys.exit(f"No results found in {C.BUILD}")

    print(f"provenance of {len(results)} results in {C.BUILD}\n")
    print(f"  {'result':<{NAME_W}}{'step':<10}{'inputs':>8}   verdict")
    print("  " + "-" * (NAME_W + 34))

    bad = 0
    for path in results:
        r = P.verify(path, C.ROOT)
        counts = f'{r["ok"]}/{r["total"]}' if r["total"] else "-"
        line = f'  {r["file"]:<{NAME_W}}{r["step"]:<10}{counts:>8}   {r["verdict"]}'
        if r["reasons"]:
            line += " - " + "; ".join(r["reasons"][:2])
        print(line)
        if r["verdict"] != P.CURRENT:
            bad += 1

    print()
    if bad:
        print(f"  {bad} of {len(results)} results are not CURRENT.")
        print("    UNSTAMPED — written before the guard existed. Re-run that step.")
        print("    STALE     — an input changed after the result was written.")
        print("    MISSING   — a file the result depended on is gone.")
        print("  Nothing was re-run and nothing was deleted.")
    else:
        print("  Every result matches the inputs recorded for it.")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Run it against the real build folder**

Run: `python coverage-optimizer/check_build.py`

Expected: every one of the nine JSON files in `build/` reads `UNSTAMPED` with `-` inputs, the summary line says `9 of 9 results are not CURRENT`, and exit status is 1. This is the correct starting state — no step has been re-run under the guard yet, so nothing is known about any of them.

- [ ] **Step 3: Commit**

```bash
git add coverage-optimizer/check_build.py
git commit -m "Add a checker that says which results still match their inputs"
```

---

## Task 3: The claims audit

**Files:**
- Modify: `docs/analysis-2026-07/FINDINGS.md` (append a new numbered section after the existing section 7)

**Interfaces:**
- Consumes: nothing in code.
- Produces: the list of repairs that Tasks 4, 5 and 8 carry out. If the audit finds a repair not already covered by those tasks, add it to Task 8.

This task is reading, not computing. Do not re-run any step here.

- [ ] **Step 1: Audit the four claims that already reached the published report**

These are first because they are the only optimizer claims a reader outside the repository has seen. Each lives in `PROJECT_STATUS.md`. For each, open the step that produces it, find the line that computes it, and record the value actually stored in `build/`.

| Claim in `PROJECT_STATUS.md` | Produced by | Stored in |
|---|---|---|
| 70 ambulances reach the 95% / 30-minute target | `step5_optimize.py` | `build/optimizer_results.json` → `scenarios[0].fleet_for_95pct` |
| 42.8% of demand uncoverable with only 38 `emergency=yes` hospitals | `step4_coverage_map.py` | `build/feasibility.json` → `pct_demand_uncoverable` |
| Static placement worth ~26 points; hourly relocation ~0.3 | `step5`, `step6` | `build/relocation_diagnosis.json` → `hypothesis_B_saturation.optimizer_advantage_points` |
| Travel time calibrated to the real 6.0-minute median; speed a proven lower bound | `step3_traveltime.py` | `build/traveltime_params.json` |

Assign each a claim verdict: **Holds** (says what was measured), **Wrong quantity** (describes one thing, measured another), **Overstated** (true but stronger than the evidence), **Untraceable** (cannot find what produced it).

- [ ] **Step 2: Audit the remaining claims, step by step**

For each of steps 1 through 8 in order, collect every factual claim from three places — what the script prints, its module docstring, and the section of `coverage-optimizer/README.md` describing it — and give each a verdict. Findings 1, 2 and 4 above are already known; confirm them and look for others.

Pay particular attention to two things already spotted and not yet resolved:

1. `README.md:156` quotes "just 2 of the top-20 busiest zones stay in the top 20 all day". That number lives only in the orphan `build/spatial_stability.json` (`zones_always_in_top20`). Step 6 computes the top-20 sets at `step6_why_relocation_fails.py:87` but never reduces them to this count. Verdict: **Untraceable**. Task 4 restores the producer.
2. `build/spatial_stability.json` records `volume_swing: 5.25`, while `PROJECT_STATUS.md` says call volume swings 10.8× across the day. These may be different quantities — a swing in the per-zone demand map versus city-wide call volume — but nothing says so. Establish which, and record the answer.

- [ ] **Step 3: Write the audit into FINDINGS.md**

Append a new numbered section (the file currently ends at section 7). It must contain the full claim → source → verdict table, and it must state the limit of the exercise in these terms:

> This audit establishes that every claim examined either holds or has been corrected. It does not establish that no further problems exist.

- [ ] **Step 4: Commit**

```bash
git add docs/analysis-2026-07/FINDINGS.md
git commit -m "Audit every claim the optimizer makes against what it computed"
```

---

## Task 4: Restore the two orphan producers

**Files:**
- Modify: `coverage-optimizer/step5_optimize.py:435-437`
- Modify: `coverage-optimizer/step6_why_relocation_fails.py:87-88`, `:213-219`
- Delete: `coverage-optimizer/build/spatial_stability.json`
- Modify: `coverage-optimizer/README.md:156`

**Interfaces:**
- Consumes: nothing from earlier tasks.
- Produces: `build/alloc_static.npy` gains a producer in step 5. `build/relocation_diagnosis.json` gains the key `hypothesis_A_static_demand.zones_always_in_top20` (an `int`), which Task 8 cites from the README.

`call-agent/frontend/fleet_dispatcher.py:200` loads `alloc_static.npy` at runtime. Nothing in the repository writes it. A clean checkout that runs all eight steps produces no such file and the demo fails on startup. That is what this task fixes.

- [ ] **Step 1: Confirm the failure before fixing it**

Run:

```bash
python -c "import pathlib,sys; sys.path.insert(0,'coverage-optimizer'); import config as C; print('alloc_static.npy present:', (C.BUILD/'alloc_static.npy').exists())"
```

Expected: `alloc_static.npy present: True` — it exists only because it was committed long ago. Then confirm no script writes it:

```bash
grep -rn "alloc_static" coverage-optimizer/*.py
```

Expected: no output. That is the bug — a runtime dependency with no producer.

- [ ] **Step 2: Make step 5 save the static allocation it already computes**

`step5_optimize.py:435` computes `x_static`. Immediately after line 437 (after `static_by_period` is built), add:

```python
    # The live demo (call-agent/frontend/fleet_dispatcher.py) loads this at runtime.
    # It was previously absent from every script in the package, so a clean
    # checkout produced a build the demo could not start against.
    np.save(C.BUILD / "alloc_static.npy", x_static)
    print(f"  static allocation -> build/alloc_static.npy ({int(x_static.sum())} units)")
```

- [ ] **Step 3: Make step 6 compute the number the README quotes**

At `step6_why_relocation_fails.py:87` the top-20 sets are built. Immediately after line 88 (after `overlap` is computed), add:

```python
    # README quotes "just 2 of the top-20 busiest zones stay in the top 20 all
    # day". That number used to live in a build/spatial_stability.json which no
    # script writes any more, so the claim had become unreproducible.
    zones_always_in_top20 = len(set.intersection(*top20))
```

Then in the `relocation_diagnosis.json` payload at line 213, add one key inside `hypothesis_A_static_demand`, after `top20_consecutive_overlap`:

```python
            "zones_always_in_top20": int(zones_always_in_top20),
```

- [ ] **Step 4: Delete the superseded orphan**

`spatial_stability.json`'s three shared values are byte-identical to those already in `relocation_diagnosis.json` under different key names; the fourth is now computed by step 6. It is a duplicate under an obsolete schema.

```bash
git rm coverage-optimizer/build/spatial_stability.json
```

- [ ] **Step 5: Point the README at the file that is actually produced**

In `coverage-optimizer/README.md:156`, the sentence quoting 0.68 and the 2 zones must cite `build/relocation_diagnosis.json`. Do not change the numbers — they are unchanged, only their home is.

- [ ] **Step 6: Verify both producers exist**

Run:

```bash
grep -n "alloc_static" coverage-optimizer/step5_optimize.py
grep -n "zones_always_in_top20" coverage-optimizer/step6_why_relocation_fails.py
```

Expected: one match in step 5, two in step 6 (the computation and the payload key). The values themselves are produced by the re-run in Task 7.

- [ ] **Step 7: Commit**

```bash
git add coverage-optimizer/step5_optimize.py coverage-optimizer/step6_why_relocation_fails.py coverage-optimizer/README.md
git commit -m "Give the demo's fleet file and the README's stability figure a producer"
```

---

## Task 5: Repair step 8

**Files:**
- Modify: `coverage-optimizer/step8_queueing.py:143-158` (validation block), `:184-201` (reallocation headline), `:1-25` (docstring)

**Interfaces:**
- Consumes: nothing from earlier tasks.
- Produces: `queueing_results.json` keeps every existing key. The `validation` object loses `relative_error` and gains `comparable: false` (a `bool`) and `note` (a `str`). Task 8 cites these.

The decision taken in the spec: **keep the model and its 0.2-minute prediction; remove the false comparison.**

- [ ] **Step 1: Replace the validation block**

Replace `step8_queueing.py:143-158` entirely with:

```python
    # ---------------------------------------------------------------- validation
    #
    # THIS MODEL CANNOT BE VALIDATED AGAINST THIS DATA, AND SAYING SO IS THE
    # HONEST ANSWER.
    #
    # It used to be compared against calibration.json's 6.2-minute figure and
    # reported as "off by 97%", blaming either the 30-minute service time or the
    # station-bound assumption. Neither was the cause. The two numbers are not
    # the same quantity:
    #
    #   this model measures : time a call waits for a free VEHICLE
    #   the 6.2 minutes is  : time from call received to unit dispatched
    #
    # training-kit/calibrate.py already settled what that 6.2 minutes is. It
    # correlated the delay against call volume hour by hour, obtained r = +0.025,
    # and concluded — in its own words — that this is "NOT queueing for a
    # vehicle; it is the fixed cost of a HUMAN processing the call". That finding
    # is the foundation of the whole project; it is why the Call Agent exists.
    #
    # So the model's near-zero answer is not a failure. At 11% fleet utilisation
    # it is what queueing theory should say. Delhi's data contains no measurement
    # of time spent waiting for a vehicle, so there is nothing here to check it
    # against, and the figure below is a PREDICTION rather than a validated
    # result.
    w_actual, waits = system_wait(calls, units)
    print("-" * 72)
    print("WHAT THIS MODEL PREDICTS  (and why it is not validated)")
    print("-" * 72)
    print(f"  predicted mean wait for a free unit : {w_actual:.2f} min")
    print(f"  assumption behind it                : {SERVICE_MIN:.0f} min busy per call")
    print()
    print(f"  This is NOT checked against the {obs['mean_min']:.1f}-minute figure in")
    print(f"  calibration.json (n={obs['n_rows']:,}). That number is the delay from")
    print("  call received to unit dispatched, and calibrate.py established it is")
    print("  human call-processing time, not queueing: its correlation with call")
    print("  volume is +0.025. Comparing the two would be a category error.")
    print()
    print("  No measurement of vehicle-wait exists in this data, so this model is")
    print("  unvalidated and is reported as a prediction.")
```

- [ ] **Step 2: Reframe the reallocation headline**

At `step8_queueing.py:199-201` the result is announced as a percentage reduction of a 0.2-minute wait. Those three lines are a complete `if np.isfinite(w_actual) and np.isfinite(w_opt) and w_actual > 0:` statement and its two-line body — replace the whole statement, guard included, with the block below at the same indentation:

```python
    # Reporting this as a percentage was misleading: a fall from 0.20 to 0.00
    # minutes is a "100% reduction" of a quantity that was already negligible,
    # and it made a real but modest finding sound like a breakthrough. The
    # defensible result here is the imbalance, which is measured rather than
    # modelled.
    busiest_load, idlest_load = rho.max(), rho[rho > 0].min()
    print(f"\n  The wait itself is negligible either way "
          f"({w_actual:.2f} -> {w_opt:.2f} min), so it is not the finding.")
    print(f"  The finding is the IMBALANCE, and it does not depend on the queue")
    print(f"  model at all: the most stretched station runs at {busiest_load:.0%} "
          f"utilisation")
    print(f"  against {idlest_load:.0%} at the idlest — a {busiest_load/idlest_load:.0f}x "
          f"spread across a fleet")
    print(f"  that is already deployed. Levelling it moves {moved} of {fleet} units.")
```

- [ ] **Step 3: Record the change in the saved results**

In the `out` dictionary at `step8_queueing.py:231`, replace the `validation` block with:

```python
        "validation": {
            "model_mean_wait_min": round(w_actual, 2),
            "comparable": False,
            "note": ("No measurement of vehicle-wait exists in this data. The "
                     "6.2-minute figure in calibration.json is call-processing "
                     "time, not queueing (calibrate.py: r=+0.025 against call "
                     "volume), so it cannot validate this model. Reported as a "
                     "prediction."),
        },
```

- [ ] **Step 4: Update the module docstring**

`step8_queueing.py:20-25` currently claims the model "is validated the only way that means anything — against the 109,945 real observed waits. It was not fitted to them." That is the false claim in prose. Replace those lines with:

```python
The model is NOT validated, and that is stated rather than hidden. Delhi's data
contains no measurement of how long a call waits for a free vehicle, so there is
nothing to check it against. An earlier version compared it against the
call-to-dispatch delay and reported a 97% error; that delay is human
call-processing time, not queueing (training-kit/calibrate.py, r = +0.025 against
call volume), so the comparison was a category error and has been removed.
```

- [ ] **Step 5: Run step 8 and read the output**

Run: `python coverage-optimizer/step8_queueing.py`

Expected: the output no longer contains the words "off by" or any percentage error; it states the prediction, states that it is unvalidated and why, and reports the imbalance as the finding. `build/queueing_results.json` gains `validation.comparable: false`.

- [ ] **Step 6: Commit**

```bash
git add coverage-optimizer/step8_queueing.py coverage-optimizer/build/queueing_results.json
git commit -m "Stop validating the queue model against a number that is not a queue wait"
```

---

## Task 6: Wire the guard into all eight steps

**Files:**
- Modify: `coverage-optimizer/step1_build_demand.py:220`
- Modify: `coverage-optimizer/step2_fetch_hospitals.py:107-112`, `:163`
- Modify: `coverage-optimizer/step3_traveltime.py` (end of `main()`)
- Modify: `coverage-optimizer/step4_coverage_map.py:236`
- Modify: `coverage-optimizer/step5_optimize.py:504`
- Modify: `coverage-optimizer/step6_why_relocation_fails.py:213`
- Modify: `coverage-optimizer/step7_real_fleet.py:208`
- Modify: `coverage-optimizer/step8_queueing.py:236`

**Interfaces:**
- Consumes: `provenance.attach` from Task 1.
- Produces: every `build/*.json` carries a `provenance` block once its step is re-run in Task 7.

Each step gets `import provenance as P` beside its existing `import config as C`, and one `P.attach(...)` call as the last statement of `main()` — after every output exists.

- [ ] **Step 1: Step 1**

Add the import, then after `step1_summary.json` is written at line 220:

```python
    P.attach(C.BUILD / "step1_summary.json", "step1",
             inputs=[C.STATIONS_XLSX, C.DISPATCH_XLSX],
             outputs=[C.BUILD / "zones.csv", C.BUILD / "demand_hourly.csv",
                      C.BUILD / "response_times.csv"],
             root=C.ROOT)
```

- [ ] **Step 2: Step 2, including the cached path**

`step2_fetch_hospitals.py:107-112` returns early when `hospitals.csv` is cached, without writing its summary — so a cached run would leave the result permanently `UNSTAMPED`. Replace the early return with:

```python
    out_path = C.BUILD / "hospitals.csv"
    if out_path.exists() and not args.refresh:
        cached = pd.read_csv(out_path)
        print(f"Step 2 - hospitals already cached: {len(cached)} -> {out_path}")
        print("       (pass --refresh to re-query OpenStreetMap)")
        # Still write the summary and stamp it. A cached run is a real run: it
        # produces the same hospitals.csv the rest of the pipeline reads, and if
        # it stayed unstamped the guard could never report the build as CURRENT.
        (C.BUILD / "step2_summary.json").write_text(
            json.dumps({"n_hospitals": int(len(cached)), "source": "cache"}, indent=2),
            encoding="utf-8")
        P.attach(C.BUILD / "step2_summary.json", "step2",
                 inputs=[], outputs=[out_path], root=C.ROOT)
        return
```

Then handle the fresh-fetch path. After the existing summary write at line 163, add:

```python
    (C.BUILD / "step2_summary.json").write_text(
        json.dumps({"n_hospitals": int(len(hospitals)),
                    "source": "openstreetmap"}, indent=2),
        encoding="utf-8")
    P.attach(C.BUILD / "step2_summary.json", "step2",
             inputs=[], outputs=[out_path], root=C.ROOT)
```

`inputs` is empty on both paths and that is correct: this step's input is the Overpass API or a cache of it, neither of which is a file in this repository. The `source` key records which one it was.

- [ ] **Step 3: Step 3 — attach at the very end, not where the JSON is written**

`traveltime_params.json` is written at line 276, but `bases.csv` and the matrices are written at lines 286–339. Attaching at 276 would fingerprint outputs that do not exist yet. Add as the last statement of `main()`:

```python
    P.attach(C.BUILD / "traveltime_params.json", "step3",
             inputs=[C.BUILD / "zones.csv", C.BUILD / "hospitals.csv",
                     C.BUILD / "response_times.csv", C.CRASHES_XLSX],
             outputs=[C.BUILD / "bases.csv", C.BUILD / "tt_base_to_zone.npy",
                      C.BUILD / "tt_zone_to_hospital.npy",
                      C.BUILD / "zone_hospital_time.csv",
                      C.BUILD / "time_budget_Ti.npy"],
             root=C.ROOT)
```

- [ ] **Step 4: Step 4 — give the results a top-level key first**

`feasibility.json` is currently a bare JSON list, and a provenance block needs an object. At line 236 replace the write with:

```python
    (C.BUILD / "feasibility.json").write_text(
        json.dumps({"scenarios": payload}, indent=2), encoding="utf-8")
    P.attach(C.BUILD / "feasibility.json", "step4",
             inputs=[C.BUILD / "zones.csv", C.BUILD / "hospitals.csv",
                     C.BUILD / "tt_zone_to_hospital.npy"],
             outputs=[], root=C.ROOT)
```

Nothing reads `feasibility.json` — verified by searching the repository — so the shape change breaks no consumer. Note the change in the step's docstring.

- [ ] **Step 5: Steps 5 and 6**

After `optimizer_results.json` is written at `step5_optimize.py:504`:

```python
    P.attach(C.BUILD / "optimizer_results.json", "step5",
             inputs=[C.BUILD / "zones.csv", C.BUILD / "hospitals.csv",
                     C.BUILD / "demand_hourly.csv",
                     C.BUILD / "tt_base_to_zone.npy",
                     C.BUILD / "tt_zone_to_hospital.npy"],
             outputs=[C.BUILD / "alloc_static.npy"], root=C.ROOT)
```

After `relocation_diagnosis.json` is written at `step6_why_relocation_fails.py:213`:

```python
    P.attach(C.BUILD / "relocation_diagnosis.json", "step6",
             inputs=[C.BUILD / "zones.csv", C.BUILD / "hospitals.csv",
                     C.BUILD / "demand_hourly.csv",
                     C.BUILD / "tt_base_to_zone.npy",
                     C.BUILD / "tt_zone_to_hospital.npy"],
             outputs=[], root=C.ROOT)
```

- [ ] **Step 6: Steps 7 and 8**

After `real_fleet_results.json` is written at `step7_real_fleet.py:208`:

```python
    P.attach(C.BUILD / "real_fleet_results.json", "step7",
             inputs=[CAL, C.BUILD / "zones.csv", C.BUILD / "bases.csv",
                     C.BUILD / "tt_base_to_zone.npy"],
             outputs=[], root=C.ROOT)
```

After `queueing_results.json` is written at `step8_queueing.py:236`:

```python
    P.attach(C.BUILD / "queueing_results.json", "step8",
             inputs=[CAL], outputs=[], root=C.ROOT)
```

- [ ] **Step 7: Verify every step imports and calls the guard**

Run:

```bash
grep -c "provenance" coverage-optimizer/step*.py
```

Expected: `2` for each of the eight files (the import and the call), except `step2_fetch_hospitals.py` which reports `3` because it attaches on both the cached and the fresh path.

- [ ] **Step 8: Commit**

```bash
git add coverage-optimizer/step1_build_demand.py coverage-optimizer/step2_fetch_hospitals.py coverage-optimizer/step3_traveltime.py coverage-optimizer/step4_coverage_map.py coverage-optimizer/step5_optimize.py coverage-optimizer/step6_why_relocation_fails.py coverage-optimizer/step7_real_fleet.py coverage-optimizer/step8_queueing.py
git commit -m "Make every step record the inputs its results came from"
```

---

## Task 7: Re-run the pipeline and compare

**Files:**
- Modify: `coverage-optimizer/build/*` (regenerated)
- Create: `docs/analysis-2026-07/results/optimizer_rerun_2026-08-01.md` (the comparison)

**Interfaces:**
- Consumes: every change from Tasks 4, 5 and 6.
- Produces: a build where `check_build.py` exits 0, and a written old-versus-new comparison that Task 8 draws on.

Close other applications first. The model-free steps are light, but steps 5 and 6 run dozens of solver passes.

- [ ] **Step 1: Record the current numbers before overwriting them**

```bash
mkdir -p /tmp/psap_before && cp coverage-optimizer/build/*.json /tmp/psap_before/
```

These are the 26 July (steps 1–6) and 12 July (steps 7–8) values. They are the baseline the comparison is written against.

- [ ] **Step 2: Run all eight steps in order**

```bash
cd coverage-optimizer && python step1_build_demand.py && python step2_fetch_hospitals.py && python step3_traveltime.py && python step4_coverage_map.py && python step5_optimize.py && python step6_why_relocation_fails.py && python step7_real_fleet.py && python step8_queueing.py
```

Step 2 will print `hospitals already cached` and will not touch the network. Do not pass `--refresh`. Do not pass `--solver highs`.

- [ ] **Step 3: Confirm the guard is now satisfied**

Run: `python coverage-optimizer/check_build.py`

Expected: every result reads `CURRENT`, the summary says every result matches, exit status 0. If anything reads `STALE`, a step wrote an output after the step that stamped it — fix the ordering rather than re-running until it passes.

- [ ] **Step 4: Confirm the demo's missing file now has a producer**

```bash
python -c "import sys; sys.path.insert(0,'coverage-optimizer'); import config as C, numpy as np; a=np.load(C.BUILD/'alloc_static.npy'); print('alloc_static.npy', a.shape, 'units:', int(a.sum()))"
```

Expected: a one-dimensional array whose length equals the number of bases, with a positive unit total. This is the file `fleet_dispatcher.py:200` loads.

- [ ] **Step 5: Write the comparison**

Create `docs/analysis-2026-07/results/optimizer_rerun_2026-08-01.md` comparing before against after for every published figure: `fleet_for_95pct`, `pct_demand_uncoverable` for both hospital scenarios, `optimizer_advantage_points`, `mean_hour_correlation`, `imbalance_ratio`, and the travel-time parameters.

State plainly for each whether it moved. **If a figure moved, that is a finding and is reported as one** — including which published document repeats it — not smoothed over. If nothing moved, say that: two independent runs two weeks apart producing identical results is itself worth recording.

- [ ] **Step 6: Commit**

```bash
git add coverage-optimizer/build docs/analysis-2026-07/results/optimizer_rerun_2026-08-01.md
git commit -m "Re-run all eight steps under the guard, and compare against the old numbers"
```

---

## Task 8: Correct the documents

**Files:**
- Modify: `coverage-optimizer/README.md`
- Modify: `PROJECT_STATUS.md` (only if Task 3 or Task 7 proved a published number wrong)
- Modify: `docs/analysis-2026-07/FINDINGS.md` (close out the audit section)

**Interfaces:**
- Consumes: the audit table from Task 3, the step 8 changes from Task 5, the comparison from Task 7.
- Produces: the final state of the documentation. No code.

- [ ] **Step 1: Bring steps 7 and 8 into the README's run instructions**

`README.md:10-17` lists steps 1 through 6 only. Steps 7 and 8 exist, run, and write committed results. Replace the run block with:

```
python step1_build_demand.py         # dispatch log   -> demand zones + hourly profile
python step2_fetch_hospitals.py      # OpenStreetMap  -> hospital locations (cached)
python step3_traveltime.py           # calibrate travel time, build the matrices
python step4_coverage_map.py         # is 30 min even achievable?   <- headline result
python step5_optimize.py             # fleet sweep + MEXCLP + the relocation frontier
python step6_why_relocation_fails.py # diagnose WHY relocation gains so little
python step7_real_fleet.py           # the 817 real deployed units vs the optimal ones
python step8_queueing.py             # each station as its own queue (unvalidated)
python check_build.py                # do these results match the inputs they claim?
```

- [ ] **Step 2: Correct the README's claims about step 8**

Any README text describing step 8 as validated must go. Replace it with the position taken in Task 5: the model predicts a near-zero wait, that is what queueing theory should say at 11% utilisation, and no measurement exists in this data to check it against.

- [ ] **Step 3: Add the guard to the README's own documentation**

Add a short section covering what `check_build.py` reports, what the four verdicts mean, and why fingerprints rather than dates. Include the fact that prompted it: on 1 August the build held results from two generations and nothing recorded which was which.

- [ ] **Step 4: Update the known-limitations list**

`README.md:188-200` lists the optimizer's known limitations. Anything the audit resolved comes off; anything it found goes on.

- [ ] **Step 5: Correct PROJECT_STATUS.md only if a number actually moved**

If Task 3 or Task 7 proved a published figure wrong, correct it and call out the superseded value in italics, following the convention already used in that file for the Bengaluru comparison on 1 August. **If nothing moved, change nothing here** — an unnecessary edit to the headline report is its own small harm.

- [ ] **Step 6: Verify every claim in the audit table has an outcome**

Re-read the audit section written in Task 3. Every claim marked *Wrong quantity*, *Overstated* or *Untraceable* must now name either the commit that fixed it or the reason it cannot be fixed. None may be left with a verdict and no outcome.

- [ ] **Step 7: Final verification**

```bash
python coverage-optimizer/provenance_test.py
python coverage-optimizer/check_build.py
```

Expected: `6/6 PASS` and exit 0; every result `CURRENT` and exit 0.

- [ ] **Step 8: Commit**

```bash
git add coverage-optimizer/README.md docs/analysis-2026-07/FINDINGS.md PROJECT_STATUS.md
git commit -m "Bring the optimizer's documentation back in line with what it computes"
```

---

## Done when

- `provenance_test.py` prints `6/6 PASS`.
- `check_build.py` reports every result `CURRENT` and exits 0.
- Every claim in the audit table carries a verdict, and every failing claim carries either a fix or a written reason it cannot be fixed.
- `alloc_static.npy` has a producer, and the demo's runtime dependency is no longer an orphan.
- Steps 7 and 8 have been re-run and their numbers compared in writing against the old ones.
- Step 8 no longer claims to be validated.
