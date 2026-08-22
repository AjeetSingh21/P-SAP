# Real mobilisation time in the ETA the console reports

**Date:** 2026-08-07
**Status:** design approved, not yet implemented
**Touches:** `call-agent/frontend/fleet_dispatcher.py`, `call-agent/console/session.py`,
`call-agent/mtp2_eval/` (one new test), `PROJECT_STATUS.md`

## The problem

Every ETA the console shows an operator is the travel leg alone. It carries no
mobilisation time, because the model it comes from carries none.

`fleet_dispatcher.py:514` reads the ETA straight out of the optimizer's matrix:

```python
eta = float(self.tt[base_id, zone_id])
```

`tt_base_to_zone.npy` is `turnout + distance × slope`, and `step3_traveltime.py` fitted
`turnout` to **zero** — 6.6 × 10⁻²² minutes, the lower bound of the `[0, 5]` box it was
constrained to. The fit wanted a negative turnout and was stopped at the floor. The term
exists in the formula and does no work.

That was invisible until real ambulance data arrived. `datasets/ambulance-2018.xlsx`
records a `Pre-travel delay (in secs)` on every row, and over 170,913 usable Delhi CATS
runs its median is **2.18 minutes** (measured by
`coverage-optimizer/recalibrate_on_ambulances.py`, 7 August 2026).

The gap is visible in the arithmetic of any dispatch. From the 7 August gate run:

```
SARAI ROHILLA -> KAROL BAGH   1.74 km x 5.754 min/km + 0 turnout =  9.99 min  (shown as 10.0)
SARAI ROHILLA -> D.B.G.ROAD   1.97 km x 5.754 min/km + 0 turnout = 11.32 min  (shown as 11.3)
```

Pure distance × slope. A dispatcher reading "ETA 10.0 min" is being told the ambulance
arrives about two minutes before it really can, on every single call.

This is the one item from the ambulance findings that concerns **what the live system tells
a person**, rather than what a document claims. Everything else from that work was recorded
in `docs/analysis-2026-07/AMBULANCE_2018_FINDINGS.md` and changed no behaviour.

## What this does NOT do

The obvious fix — refit the travel model on ambulance times and regenerate `build/` — was
attempted on 7 August and **deliberately refused**. The per-row fit returns R² = −0.017,
worse than predicting the mean, with an implied speed of 3.3 km/h. Adopting it would make
the optimizer worse while looking like an upgrade. See §2 and §5 of the findings document.

So this change does not touch the travel model, the matrices, or any optimizer result. It
adds the one quantity that **is** cleanly measured — mobilisation — at the point where the
console reports a time to a human.

Explicitly unchanged:

- `build/` artifacts of every kind. `check_build.py` stays 8/8 `CURRENT`.
- `time_budget_Ti.npy`, `ON_SCENE_MIN`, `TOTAL_BUDGET_MIN`.
- The published coverage figures (42.8% uncoverable, fleet 70, the 26-point gap).
- **Which ambulance is dispatched.** See below — this is a property worth stating precisely.

## Why unit selection cannot change

`fleet_dispatcher.py:504` ranks bases for a zone by travel time:

```python
order = np.argsort(self.tt[:, zone_id])
```

Turnout is a single constant added to every base→zone pair. Adding a constant to every
element of a vector leaves its `argsort` identical, so the nearest staffed base is the same
base, and the assignment loop that walks `order` produces the same units in the same
sequence.

**Verdicts move; selection does not.** That is the whole safety argument for this change
being narrow, and a test asserts it rather than trusting the reasoning.

## Design

### The constant

One named constant in `fleet_dispatcher.py`, carrying its own provenance:

```python
# Median pre-travel delay over 170,913 real CATS runs
# (datasets/ambulance-2018.xlsx, "Pre-travel delay (in secs)"), measured by
# coverage-optimizer/recalibrate_on_ambulances.py on 2026-08-07.
#
# The optimizer's own fitted turnout is 0.0 - step3's fit hit the lower bound of
# its [0,5] box - so tt_base_to_zone.npy is pure distance x slope and every ETA
# read from it is short by roughly this much. This is added HERE rather than
# rebuilt into the matrix because refitting the travel model on ambulance data
# was tested and refused (R2 = -0.017); see
# docs/analysis-2026-07/AMBULANCE_2018_FINDINGS.md
TURNOUT_MIN = 2.18
```

It lives at the point of use, not in a build artifact. `traveltime_params.json` is
`step3_traveltime.py`'s generated output; hand-adding a key to it would leave a generated
file no longer matching its generator, which is the exact class of drift `check_build.py`
exists to catch.

### The modelled path

`Assignment` keeps the raw matrix value alongside the reported one, because the breakdown is
what makes the new number legible:

| field | meaning |
|---|---|
| `travel_min` | base → scene, straight from `tt_base_to_zone.npy`. New field. |
| `eta_min` | `travel_min + TURNOUT_MIN` — time until the ambulance is at the scene. |

`within_budget` and `meets_standard` need **no code change**. They already compare against
`eta_min` and `total_min`, so both tighten automatically once `eta_min` grows.

`chain()` splits its first leg so the total explains itself:

```
Mobilise            2.2 min
Base → scene       10.0 min
Care on scene      10.0 min
Scene → hospital    2.7 min
TOTAL              24.9 min
```

Without the split, the total simply grows by two minutes for no reason a reader can see.

### The road path

`console/session.py:213` attaches a real OSRM drive time as `road_eta_min`, kept
deliberately separate from the modelled figure — its docstring says the two "are not the
same claim and the screen must not blur them".

`road_eta_min` gets the same `+ TURNOUT_MIN`. A router returns drive time; mobilisation
happens before driving and applies to both paths equally. Leaving it out of one would put
the two numbers on different bases and make the router look faster than the model when it is
simply measuring less — precisely the blurring that docstring forbids.

`road_km` and `road_hospital_km` are untouched: distance is unaffected by mobilisation.

## Consequences, measured before implementing

Computed over all 174 zones against the nearest **staffed** base (49 bases carry
allocation), on the current `build/`:

| | Before | After |
|---|---|---|
| Zones meeting the 30-min standard | 174 | **159** |
| Demand meeting it | 100.00% | **89.88%** |
| Median chain | 21.9 min | 24.1 min |

**15 zones flip from MEETS to MISSES**, carrying 10.12% of demand: VASANT VIHAR,
PUNJABI BAGH, DWARKA SOUTH, TILAK MARG, CHANAKYA PURI, JAITPUR, PARSHANT VIHAR, GHAZIPUR,
NEW FRIENDS COLONY, VIJAY VIHAR, GOKUL PURI, PREET VIHAR, NIHAL VIHAR, IGI T-3, JAMIA NAGAR.

Those dispatches genuinely cannot close the 30-minute chain once mobilisation is counted. An
operator currently sees MEETS on all fifteen. That is the change: they were never meeting
it, and the screen said they were.

The drop from "100% of demand meets the standard" to 89.88% will need explaining wherever
the old figure is quoted, and `PROJECT_STATUS.md` is updated as part of this work rather
than after it.

## Testing

### The existing gates cannot catch this

All 8 pipeline scenarios were checked against the change before designing it. Every one that
dispatches stays MEETS, worst case 26.2 min against a 30-minute budget:

```
23.4 -> 25.6    17.6 -> 19.8    17.6 -> 19.8    18.7 -> 20.9
24.0 -> 26.2    17.6 -> 19.8    22.7 -> 24.9
```

(The eighth, *Phone snatching, nobody hurt*, correctly dispatches no ambulance.)

So the suite passes identically before and after. **No scenario sits near the boundary**,
which means the gates would not notice if this change were reverted, mis-signed, or applied
twice. That gap is closed here rather than left.

### New test — `turnout_test.py`

Three assertions, in `call-agent/mtp2_eval/`, following the existing gate style (prints a
verdict, exits non-zero on failure):

1. **The ETA carries mobilisation.** For a sample of zones, `assignment.eta_min` exceeds
   `tt[base_id, zone_id]` by exactly `TURNOUT_MIN`, and `travel_min` equals the raw matrix
   value. Catches a missing, doubled, or wrongly-signed constant.
2. **Selection is unchanged.** For every zone, the units assigned are identical to those
   chosen when ranking on the raw matrix. This is the safety property from §"Why unit
   selection cannot change", asserted rather than argued.
3. **A boundary zone reports MISSES.** `VASANT VIHAR` meets the standard on travel alone and
   misses it with mobilisation counted. This is the only assertion that fails if the change
   is reverted, and the reason the test exists.

### Regression

The full suite must still pass 8/8 afterwards, and `check_build.py` must still report 8/8
`CURRENT` — the latter confirming no build artifact was disturbed.

## Documentation

`PROJECT_STATUS.md` gains a note that the console's ETA now includes measured mobilisation,
that 89.88% of demand meets the 30-minute standard on that basis, and that the optimizer's
own figures remain on the zero-turnout model and are therefore not directly comparable. The
existing house convention applies: the superseded wording is quoted rather than deleted.
