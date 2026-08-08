# Ambulance Turnout in the Console ETA — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add the 2.18 minutes of measured mobilisation time to every ETA the console reports, so a dispatcher is told when the ambulance actually arrives.

**Architecture:** One named constant `TURNOUT_MIN` in `fleet_dispatcher.py`, added at the single point where an ETA is formed from the optimizer's travel matrix, and at the single point where a real-road ETA is formed in `session.py`. Nothing in `coverage-optimizer/build/` is touched, so every optimizer result stays valid and `check_build.py` stays 8/8 `CURRENT`. Verdicts (`meets_standard`, `within_budget`) tighten automatically because they already read the fields being changed.

**Tech Stack:** Python 3.12, numpy, pandas, dataclasses. Tests are plain scripts that print a verdict and exit non-zero — no pytest. Run with `call-agent/.venv/Scripts/python.exe`.

**Spec:** `docs/superpowers/specs/2026-08-07-ambulance-turnout-in-eta-design.md`

## Global Constraints

- `TURNOUT_MIN = 2.18` — the median `Pre-travel delay (in secs)` over 170,913 real CATS runs in `datasets/ambulance-2018.xlsx`. Never round it, never re-derive it, never read it from a build artifact.
- **Do not modify anything under `coverage-optimizer/build/`.** `check_build.py` must report 8/8 `CURRENT` at the end.
- **Do not modify `time_budget_Ti.npy`, `ON_SCENE_MIN` (10.0), or `TOTAL_BUDGET_MIN` (30.0).**
- **Unit selection must not change.** Turnout is a constant added to every base→zone pair, so `np.argsort` cannot move. Task 1 asserts this.
- All tests run from `call-agent/mtp2_eval/` using `call-agent/.venv/Scripts/python.exe`. The venv is required — Whisper and torch live only there.
- Follow the house test style: module docstring explaining *why*, data constants at the top, `main() -> int`, `raise SystemExit(main())`, one `PASS`/`FAIL` line per check, a `fails` list, and a final count.

---

### Task 1: The constant, and mobilisation in the modelled ETA

**Files:**
- Create: `call-agent/mtp2_eval/turnout_test.py`
- Modify: `call-agent/frontend/fleet_dispatcher.py` (constant near line 37; `Assignment` at 207-213; `dispatch()` at 514-522)

**Interfaces:**
- Consumes: nothing — this is the first task.
- Produces: `fleet_dispatcher.TURNOUT_MIN: float`; `Assignment.travel_min: float` (base→scene travel alone, raw from the matrix); `Assignment.eta_min: float` (now `travel_min + TURNOUT_MIN`). Tasks 2 and 3 both rely on these names.

- [ ] **Step 1: Write the failing test**

Create `call-agent/mtp2_eval/turnout_test.py`:

```python
"""The ETA an operator sees must include the time the ambulance takes to LEAVE.

WHY THIS EXISTS
---------------
`tt_base_to_zone.npy` is `turnout + distance x slope`, and step3 fitted `turnout` to zero -
6.6e-22 minutes, the lower bound of its [0,5] box. So every ETA read from that matrix is
pure travel, and the console has been telling dispatchers an ambulance arrives about two
minutes before it can.

Real Delhi CATS runs record a median pre-travel delay of 2.18 minutes over 170,913
dispatches (`datasets/ambulance-2018.xlsx`). That is what `TURNOUT_MIN` carries.

WHAT THIS GUARDS
----------------
Check 3 is the one that matters. The 8 pipeline scenarios all clear the 30-minute standard
with room to spare, so the existing gates pass identically with or without this change -
they cannot tell if it is reverted, doubled, or applied with the wrong sign. VASANT VIHAR
can: it closes the chain on travel alone and misses it once mobilisation counts.

    call-agent\\.venv\\Scripts\\python.exe call-agent\\mtp2_eval\\turnout_test.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "frontend"))

import fleet_dispatcher as fleet  # noqa: E402

# A zone that meets the 30-minute standard on travel alone and misses it with
# mobilisation counted. One of 15 such zones measured across all 174 on 2026-08-07;
# see docs/superpowers/specs/2026-08-07-ambulance-turnout-in-eta-design.md
BOUNDARY_ZONE = "VASANT VIHAR"

SAMPLE = 25          # zones to check for the arithmetic; all zones are checked for selection


def main() -> int:
    ok_build, why = fleet.check_requirements()
    if not ok_build:
        print(f"  cannot run - {why}")
        return 2

    d = fleet.get_dispatcher()
    zones = d.zone_options()
    fails: list[str] = []

    # --- 1. the ETA carries mobilisation, and travel is still reported separately -----
    print("=" * 78)
    print("  1. eta_min = travel_min + TURNOUT_MIN, and travel_min is the raw matrix value")
    print("=" * 78)
    for zone_id, name in zones[:SAMPLE]:
        disp = d.dispatch(zone_id, 1)
        a = disp.lead
        if a is None:
            continue
        raw = float(d.tt[a.base_id, zone_id])
        good = (abs(a.travel_min - raw) < 1e-9
                and abs(a.eta_min - (raw + fleet.TURNOUT_MIN)) < 1e-9)
        if not good:
            fails.append(f"{name}: raw={raw:.4f} travel_min={a.travel_min:.4f} "
                         f"eta_min={a.eta_min:.4f} (expected eta {raw + fleet.TURNOUT_MIN:.4f})")
        print(f"  {'PASS' if good else 'FAIL'}  {name:<28} "
              f"travel {a.travel_min:5.1f} + {fleet.TURNOUT_MIN:.2f} = eta {a.eta_min:5.1f}")

    # --- 2. selection is unchanged ---------------------------------------------------
    # Turnout is a constant added to every base->zone pair, so argsort cannot move and
    # the lead unit must still come from the nearest STAFFED base by RAW travel time.
    print("\n" + "=" * 78)
    print("  2. the lead base is still the nearest staffed base by raw travel time")
    print("=" * 78)
    staffed = np.where(d.alloc > 0)[0]
    moved = 0
    for zone_id, name in zones:
        disp = d.dispatch(zone_id, 1)
        if disp.lead is None:
            continue
        want = int(staffed[np.argmin(d.tt[staffed, zone_id])])
        if disp.lead.base_id != want:
            moved += 1
            fails.append(f"{name}: lead base {disp.lead.base_id}, nearest staffed is {want}")
    print(f"  {'PASS' if moved == 0 else 'FAIL'}  {len(zones)} zones checked, "
          f"{moved} changed base")

    # --- 3. the boundary zone now misses the standard --------------------------------
    print("\n" + "=" * 78)
    print(f"  3. {BOUNDARY_ZONE} meets the standard on travel alone, misses it with turnout")
    print("=" * 78)
    match = [zid for zid, nm in zones if nm == BOUNDARY_ZONE]
    if not match:
        fails.append(f"{BOUNDARY_ZONE} is not a zone in this build")
        print(f"  FAIL  {BOUNDARY_ZONE} not found")
    else:
        disp = d.dispatch(match[0], 1)
        a = disp.lead
        travel_only = a.travel_min + fleet.ON_SCENE_MIN + disp.hospital_min
        good = travel_only <= fleet.TOTAL_BUDGET_MIN and not disp.meets_standard
        if not good:
            fails.append(f"{BOUNDARY_ZONE}: travel-only total {travel_only:.1f}, "
                         f"with turnout {disp.total_min:.1f}, meets_standard="
                         f"{disp.meets_standard} (wanted <=30 and False)")
        print(f"  {'PASS' if good else 'FAIL'}  travel-only {travel_only:.1f} min (<=30), "
              f"with mobilisation {disp.total_min:.1f} min -> "
              f"{'MEETS' if disp.meets_standard else 'MISSES'}")

    print("\n" + "=" * 78)
    if fails:
        print(f"  {len(fails)} FAILURE(S)")
        for f in fails[:20]:
            print(f"    - {f}")
        return 1
    print("  All turnout checks pass - the ETA carries mobilisation, "
          "and no ambulance changed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 2: Run it to verify it fails**

```bash
call-agent/.venv/Scripts/python.exe call-agent/mtp2_eval/turnout_test.py
```

Expected: `AttributeError: module 'fleet_dispatcher' has no attribute 'TURNOUT_MIN'`.

- [ ] **Step 3: Add the constant**

In `call-agent/frontend/fleet_dispatcher.py`, immediately after `ON_SCENE_MIN = 10.0` (line 37):

```python
# Median pre-travel delay over 170,913 real CATS runs (datasets/ambulance-2018.xlsx,
# "Pre-travel delay (in secs)"), measured by
# coverage-optimizer/recalibrate_on_ambulances.py on 2026-08-07.
#
# The optimizer's own fitted turnout is 0.0 - step3's fit hit the lower bound of its
# [0,5] box and the term does no work - so tt_base_to_zone.npy is pure distance x slope
# and every ETA read straight from it is short by roughly this much.
#
# Added HERE rather than rebuilt into the matrix on purpose: refitting the travel model
# on ambulance data was tested on 2026-08-07 and REFUSED (per-row R2 = -0.017, worse than
# predicting the mean, implied speed 3.3 km/h). Mobilisation is the one quantity in that
# dataset that is cleanly measured, so it is the only one adopted.
# See docs/analysis-2026-07/AMBULANCE_2018_FINDINGS.md
TURNOUT_MIN = 2.18
```

- [ ] **Step 4: Add `travel_min` to `Assignment`**

Replace the `Assignment` dataclass (lines 207-213):

```python
@dataclass
class Assignment:
    unit: str             # stable call-sign, e.g. AMB-042-1
    base_id: int
    base_name: str
    travel_min: float     # base -> scene DRIVING only, straight from tt_base_to_zone.npy
    eta_min: float        # travel_min + TURNOUT_MIN: when the vehicle is actually there
    within_budget: bool   # eta <= T_i, i.e. this unit can still close the 30-min chain
```

- [ ] **Step 5: Form the ETA with mobilisation**

In `dispatch()`, replace lines 514-522:

```python
                travel = float(self.tt[base_id, zone_id])
                eta = travel + TURNOUT_MIN
                assignments.append(
                    Assignment(
                        unit=f"AMB-{base_id:03d}-{seq}",
                        base_id=base_id,
                        base_name=str(self.bases.station_name.iloc[base_id]),
                        travel_min=travel,
                        eta_min=eta,
                        within_budget=eta <= Ti,
                    )
                )
```

Do **not** touch `order = np.argsort(self.tt[:, zone_id])` on line 504. Ranking stays on raw travel time; that is what keeps selection identical.

- [ ] **Step 6: Run the test to verify it passes**

```bash
call-agent/.venv/Scripts/python.exe call-agent/mtp2_eval/turnout_test.py
```

Expected: all three checks PASS, exit 0. Check 2 must report `0 changed base`.

- [ ] **Step 7: Commit**

```bash
git add call-agent/mtp2_eval/turnout_test.py call-agent/frontend/fleet_dispatcher.py
git commit -m "The ETA now counts the two minutes before the ambulance moves"
```

---

### Task 2: Split the chain, and fix its two positional consumers

**Files:**
- Modify: `call-agent/frontend/fleet_dispatcher.py` (`chain()` at 261-267)
- Modify: `call-agent/frontend/prearrival.py:53`
- Modify: `call-agent/frontend/streamlit_app.py:989-996`

**Interfaces:**
- Consumes: `TURNOUT_MIN` and `Assignment.travel_min` from Task 1.
- Produces: `Dispatch.chain()` returning **four** `(label, minutes)` pairs — `Mobilise`, `Base → scene`, `Care on scene`, `Scene → hospital` — where it previously returned three.

**Why this task is separate:** `chain()` has four consumers and two of them read it *positionally*. Getting this wrong is silent, not loud.

- [ ] **Step 1: Fix the positional read in `prearrival.py` FIRST**

This is done before `chain()` changes, so the codebase is never in a state where the hospital notification is wrong.

`prearrival.py:53` currently reads `d.chain()[1][1]`, which is "Care on scene" only because it is the second of three legs. Adding a leg at the front would make it return the travel time under the label `on_scene_min` — a wrong clinical number sent to a hospital.

Replace line 53:

```python
        "on_scene_min": round(ON_SCENE_MIN, 1),
```

and change the import on line 21:

```python
from fleet_dispatcher import ON_SCENE_MIN, Dispatch
```

- [ ] **Step 2: Verify prearrival still works**

```bash
call-agent/.venv/Scripts/python.exe call-agent/mtp2_eval/pipeline_test.py
```

Expected: 8/8 scenarios pass. This is slow (~11-17 min); it is run here because `pipeline_test.py` is the only gate that exercises the pre-arrival notification end to end.

- [ ] **Step 3: Add a `driving_only` property and split `chain()`**

`travel_to_scene` returns `lead.eta_min`, which now includes mobilisation. The driving leg must come from the stored `travel_min` rather than being reconstructed by subtracting the constant back off — reconstructing a value the object already holds is how the two drift apart later.

Add this property immediately after `travel_to_scene` (line 249-251):

```python
    @property
    def driving_only(self) -> float:
        """The base → scene leg without mobilisation, as stored by dispatch()."""
        return self.lead.travel_min if self.lead else float("nan")
```

Then replace `chain()` (lines 261-267):

```python
    def chain(self) -> list[tuple[str, float]]:
        """The 30-minute chain, leg by leg — what the operator actually needs to see.

        Mobilise is its own leg rather than being folded into the travel time. Without
        the split the total simply grows by two minutes for no reason a reader can see,
        and the first number on screen would stop being the driving time it is labelled
        as. Consumers must NOT index this positionally — the number of legs has changed
        once already, and the two places that did index it were both silently wrong for
        a while before anyone noticed.
        """
        return [
            ("Mobilise", TURNOUT_MIN),
            ("Base → scene", self.driving_only),
            ("Care on scene", ON_SCENE_MIN),
            ("Scene → hospital", self.hospital_min),
        ]
```

The four legs sum to `total_min` exactly, as the three did before.

- [ ] **Step 4: Widen the Streamlit chain display**

`streamlit_app.py:989-996` lays out 3 legs in 4 columns and then overwrites the 4th with the total. With 4 legs, `zip` fills every column and `m[3]` clobbers "Scene → hospital".

Replace lines 989-996:

```python
    legs = d.chain()
    m = st.columns(len(legs) + 1)
    for col, (label, mins) in zip(m, legs):
        col.metric(label, f"{mins:.1f} min")
    headroom = fleet.TOTAL_BUDGET_MIN - d.total_min
    m[len(legs)].metric("Total", f"{d.total_min:.1f} min",
                        delta=f"{headroom:+.1f} min vs 30",
                        delta_color="normal" if d.meets_standard else "inverse")
```

- [ ] **Step 5: Verify the chain sums and no consumer indexes positionally**

```bash
call-agent/.venv/Scripts/python.exe -c "
import sys; sys.path.insert(0, 'call-agent/frontend')
import fleet_dispatcher as fleet
d = fleet.get_dispatcher()
disp = d.dispatch(d.zone_options()[0][0], 1)
legs = disp.chain()
print('legs:', [(k, round(v,2)) for k,v in legs])
print('sum  :', round(sum(v for _,v in legs), 4))
print('total:', round(disp.total_min, 4))
assert abs(sum(v for _,v in legs) - disp.total_min) < 1e-9, 'chain does not sum to total'
assert legs[0][0] == 'Mobilise' and abs(legs[0][1] - fleet.TURNOUT_MIN) < 1e-9
print('OK')
"
```

Expected: `OK`, with the sum equal to the total.

```bash
grep -rn "chain()\[" --include=*.py call-agent/ resource-allocation/ | grep -v '\.venv'
```

Expected: no output. Any hit is a remaining positional read and must be fixed before committing.

- [ ] **Step 6: Commit**

```bash
git add call-agent/frontend/fleet_dispatcher.py call-agent/frontend/prearrival.py call-agent/frontend/streamlit_app.py
git commit -m "Mobilisation becomes its own leg, and the two places that counted legs by position"
```

---

### Task 3: The real-road ETA

**Files:**
- Modify: `call-agent/console/session.py` (`_add_road_times`, lines 184-223)

**Interfaces:**
- Consumes: `fleet.TURNOUT_MIN` from Task 1. `session.py` already imports `fleet_dispatcher as fleet` at line 48.
- Produces: `assignment["road_eta_min"]` now including mobilisation; `assignment["road_travel_min"]` carrying the router's raw drive time.

**Why:** `road_eta_min` is OSRM drive time, kept deliberately separate from the modelled figure — the docstring says the two "are not the same claim and the screen must not blur them". Mobilisation precedes driving and applies to both. Leaving it out of one would put the two numbers on different bases and make the router look faster than the model when it is simply measuring less.

- [ ] **Step 1: Add the turnout to the road leg**

In `session.py`, replace lines 212-216:

```python
    base, scene, hosp = pts.get("base"), pts.get("scene"), pts.get("hospital")
    if base and scene:
        leg = road_eta.minutes(base, scene)
        if leg:
            # Same basis as the modelled eta_min: mobilisation, then movement. A router
            # returns driving time only, so without this the road figure and the modelled
            # figure would be different quantities sitting next to each other on screen.
            assignment["road_travel_min"] = round(leg.minutes, 1)
            assignment["road_eta_min"] = round(leg.minutes + fleet.TURNOUT_MIN, 1)
            assignment["road_km"] = round(leg.km, 1)
```

Leave the hospital leg (lines 217-221) exactly as it is — mobilisation happens once, before the vehicle moves, not again between scene and hospital.

- [ ] **Step 2: Update the docstring's key table**

In the same function, replace the table at lines 191-194:

```python
        eta_min, total_min          the calibrated model — a straight line, a detour
                                    factor and a fitted speed, plus TURNOUT_MIN.
                                    Always present.
        road_eta_min                actual roads, when a router answered, plus the same
                                    TURNOUT_MIN so it is the same claim as eta_min.
        road_travel_min, road_km    the router's raw drive time and distance.
        road_hospital_min           scene -> hospital, likewise. No turnout: the vehicle
                                    mobilises once, at the start.
```

- [ ] **Step 3: Verify with a stubbed router**

Road routing is off unless switched on and needs a live OSRM, so drive the function directly:

```bash
call-agent/.venv/Scripts/python.exe -c "
import sys; sys.path.insert(0, 'call-agent/console'); sys.path.insert(0, 'call-agent/frontend')
import session, road_eta, fleet_dispatcher as fleet
from types import SimpleNamespace
road_eta.enabled = lambda: True
road_eta.minutes = lambda a, b: SimpleNamespace(minutes=9.4, km=5.1)
road_eta.base_url = lambda: 'stub'
d = fleet.get_dispatcher()
disp = d.dispatch(d.zone_options()[0][0], 1)
a = {}
session._add_road_times(a, disp)
print(a)
assert abs(a['road_travel_min'] - 9.4) < 1e-9, 'raw drive time must be preserved'
assert abs(a['road_eta_min'] - (9.4 + fleet.TURNOUT_MIN)) < 0.05, 'road eta must carry turnout'
assert abs(a['road_hospital_min'] - 9.4) < 1e-9, 'hospital leg must NOT carry turnout'
print('OK')
"
```

Expected: `OK`. If `leg_coords` returns no base/scene for the first zone, try another zone id from `d.zone_options()`.

- [ ] **Step 4: Commit**

```bash
git add call-agent/console/session.py
git commit -m "The road ETA and the modelled ETA are now the same claim"
```

---

### Task 4: Say so in the documentation

**Files:**
- Modify: `PROJECT_STATUS.md`

**Interfaces:**
- Consumes: the measured consequences from Task 1. Produces nothing code-facing.

**House convention:** superseded wording is quoted in italics beside the correction, never silently deleted.

- [ ] **Step 1: Add the note under the console section**

Find the paragraph ending `"…because the geo-engine matches fuzzily."` (near line 181, immediately before the italic note added on 7 August). Insert **after** that italic note:

```markdown
*Mobilisation added to the ETA, 8 August 2026.* Every ETA above is the driving leg alone:
`tt_base_to_zone.npy` is `distance × slope` and step3's fitted turnout is 0.0, so the
console was reporting arrival about two minutes early on every call. Real Delhi CATS runs
record a **median 2.18-minute pre-travel delay** over 170,913 dispatches, and the console
now adds it — shown as its own `Mobilise` leg so the total explains itself.

This changes what the 30-minute standard reports. Against the current fleet plan,
**159 of 174 zones** now close the chain, carrying **89.88% of demand**, where the
travel-only figure was 174 zones and 100%. The 15 zones that moved were never meeting the
standard; the screen said they were. The median chain is 24.1 min, up from 21.9.

**The optimizer's own figures are unchanged and are not directly comparable** — they remain
on the zero-turnout model, because refitting the travel model on ambulance data was tested
and refused (per-row R² = −0.017). Only mobilisation, the one cleanly measured quantity in
that dataset, was adopted. See
[`docs/analysis-2026-07/AMBULANCE_2018_FINDINGS.md`](docs/analysis-2026-07/AMBULANCE_2018_FINDINGS.md)
and [`docs/superpowers/specs/2026-08-07-ambulance-turnout-in-eta-design.md`](docs/superpowers/specs/2026-08-07-ambulance-turnout-in-eta-design.md).
```

- [ ] **Step 2: Commit**

```bash
git add PROJECT_STATUS.md
git commit -m "Record that the console's ETA now counts mobilisation, and what it costs"
```

---

### Task 5: Full regression

**Files:**
- Modify: `call-agent/run_tests.py` (the `GATES` list at line 40, and the module docstring)

**Interfaces:** Consumes everything from Tasks 1-4. Steps 1-5 only run things; Steps 6-8 register the new gate with the runner.

- [ ] **Step 1: Confirm no build artifact was disturbed**

```bash
cd coverage-optimizer && python check_build.py
```

Expected: all 8 results `CURRENT`. Any `STALE` means something wrote into `build/` and must be reverted.

- [ ] **Step 2: Confirm `build/` is byte-identical to the pre-change backup**

```bash
diff -rq coverage-optimizer/build coverage-optimizer/build.police-calibrated.bak
```

Expected: only `Only in coverage-optimizer/build: ambulance_inferred_bases.csv`. Anything else is a regression.

- [ ] **Step 3: Run the new gate**

```bash
call-agent/.venv/Scripts/python.exe call-agent/mtp2_eval/turnout_test.py
```

Expected: 3/3 checks PASS, exit 0.

- [ ] **Step 4: Run the full suite**

Ollama must be serving with the `gemma3:7b` tag, and the machine needs ~3 GB free or `pipeline_test` will page badly. Start it with `ollama serve` in its own window if `run_tests.py` exits 2.

```bash
call-agent/.venv/Scripts/python.exe call-agent/run_tests.py
```

Expected: `All gates pass.` — 8/8, exit 0. No scenario should flip to MISSES; all seven that dispatch sit between 19.8 and 26.2 min against a 30-minute budget.

- [ ] **Step 5: Confirm the tree is clean**

```bash
git status --short
```

Expected: empty. A dirty tree after a test run means bytecode is being tracked again.

- [ ] **Step 6: Add the new gate to the runner**

In `call-agent/run_tests.py`, add to the `GATES` list after the `clarify_fold_test.py` entry:

```python
    ("turnout_test.py", "the reported ETA includes real mobilisation, and no unit moved"),
```

Then update the docstring in the same file. It was corrected on 7 August (commit `1642909`) precisely because it described three gates while running eight, so leaving it saying "eight" while running nine reintroduces the bug that commit fixed.

Two edits are needed. Change the line:

```python
All eight are GATES: any one of them exits non-zero and the suite fails.
```

to:

```python
All nine are GATES: any one of them exits non-zero and the suite fails.
```

and add this entry to the docstring's list, after the `clarify_fold_test.py` entry so the docstring order matches the `GATES` order:

```python
    turnout_test.py      the ETA an operator sees includes the 2.18 min a real CATS
                         ambulance takes to leave, and adding it moved no ambulance.
                         The other gates cannot catch this - every pipeline scenario
                         clears 30 minutes with or without the mobilisation time.
```

Also update the "first six finish in about fifteen seconds" sentence to "first seven", since `turnout_test.py` runs in well under a second and joins that group.

- [ ] **Step 7: Re-run the suite with nine gates**

```bash
call-agent/.venv/Scripts/python.exe call-agent/run_tests.py
```

Expected: `All gates pass.`, now listing `turnout_test.py` in the summary.

- [ ] **Step 8: Commit**

```bash
git add call-agent/run_tests.py
git commit -m "The turnout gate joins the suite that could not have caught it"
```

---

## Self-Review

**Spec coverage:**

| Spec section | Task |
|---|---|
| `TURNOUT_MIN` constant with provenance, at point of use | Task 1, Step 3 |
| `travel_min` field; `eta_min` = travel + turnout | Task 1, Steps 4-5 |
| `within_budget` / `meets_standard` need no change | Task 1 — verified by test check 3 |
| `chain()` splits out Mobilise | Task 2, Step 3 |
| `road_eta_min` gets the same turnout; `road_km` untouched | Task 3, Step 1 |
| Hospital leg does not get turnout | Task 3, Steps 1 and 3 |
| Test: ETA carries mobilisation | Task 1, test check 1 |
| Test: selection unchanged | Task 1, test check 2 |
| Test: boundary zone reports MISSES | Task 1, test check 3 |
| Regression: suite 8/8, `check_build` 8/8 CURRENT | Task 5, Steps 1-4 |
| `PROJECT_STATUS.md` updated with the 89.88% figure | Task 4 |

No gaps.

**Beyond the spec, and why:** the spec did not anticipate that `chain()` is read positionally in two places. `prearrival.py:53` would have sent the driving time to a hospital labelled as on-scene care time, and `streamlit_app.py` would have dropped the hospital leg from the display. Both are silent failures, so Task 2 fixes the consumers *before* changing `chain()`. Task 5 Steps 6-7 register the new gate with the runner, without which it would only ever run when someone remembered to.

**Placeholder scan:** none. Every step carries the literal code or command to run and its expected output.

**Type consistency:** `TURNOUT_MIN` (float), `Assignment.travel_min` / `Assignment.eta_min` (float), and `chain() -> list[tuple[str, float]]` are used identically in Tasks 1, 2, 3 and 5. `road_travel_min` and `road_eta_min` are introduced in Task 3 and used nowhere earlier.
