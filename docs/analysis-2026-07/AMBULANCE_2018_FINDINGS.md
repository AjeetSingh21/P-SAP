# Real ambulance data — what it closed, and what it broke (7 August 2026)

Every number below was measured on this machine on 7 August 2026 and names the script that
produced it. Nothing here is quoted from a previous session; every figure was re-run before
being written down.

`datasets/ambulance-2018.xlsx` was added to the project on 7 August 2026. It is the dataset
`scripts/ambulance_data_audit.py` concluded did not exist — and it did not, in the 22 files
that audit searched. It exists in a 23rd that arrived a week later.

It closes the project's longest-standing gap and, in the same stroke, removes the evidence
for the coverage optimizer's central premise. Both results are below, in that order.

---

## 0. What the dataset is

| | |
|---|---|
| File | `datasets/ambulance-2018.xlsx`, sheet `all`, 30.9 MB |
| Rows | **205,458** — one row per *dispatched vehicle* |
| Incidents | **199,391** distinct `Event Id` |
| Vehicles | **269** distinct `Vehicle` call-signs |
| Period | **February – August 2018**, seven consecutive months |
| Source | Delhi CATS (Centralised Accident & Trauma Services) dispatches |

Monthly volume is steady and shows no gap: 26,255 / 25,525 / 27,025 / 29,229 / 30,277 /
33,913 / 33,234 from February to August.

Columns that matter: `Event Id`, `Vehicle`, `Chief Complaint`, `Priority`,
`Pre-travel delay (in secs)`, `Response time (in secs)`, `LAT`, `LONG`.

**Read the date from `timestamp`, not `Time`.** `timestamp` is an Excel serial (origin
1899-12-30) and carries the real Feb–Aug range. The `Time` column's date part is July 2018
on every row and is not a usable date field — reading it as one makes a seven-month dataset
look like a one-month one.

> ### ⚠ This file contains personal data
> `Caller Number`, `Patient Name` and `Patient Address` are populated columns. This is real
> identifiable medical data about real people. It is **not** de-identified, it is currently
> **untracked** in git, and it must stay that way — `.gitignore` should be checked before any
> commit that touches `datasets/`, and it must not be included in any ZIP handed to a third
> party. The project already maintains `training-kit/C.Files.deidentified/` for exactly this
> reason; nothing equivalent has been done here.

**205,458 rows across 199,391 incidents is 1.03 vehicles per incident.** That ratio is worth
holding on to — it anticipates §1 without any model at all.

---

## 1. The ambulance count is now learned, and the hand-written rule over-dispatches

**Produced by** `training-kit/learn_dispatch_policy.py`, output
`training-kit/build/dispatch_policy_ambulance_p90.json`.

The count is learned the same way police-vehicle counts already were — one row per
dispatched vehicle, grouped by incident, at the 90th percentile. 59,241 of the 199,391
incidents map onto the project's four-type taxonomy; the rest (Delivery, Interhospital
Transfer, Others) are **excluded rather than guessed at**.

**Every learned cell is 1.**

| Type / severity | Incidents | Median sent | p90 chosen | Max ever |
|---|---|---|---|---|
| accident / high | 29,526 | 1 | **1** | 3 |
| medical / medium | 13,886 | 1 | **1** | 3 |
| medical / high | 5,864 | 1 | **1** | 3 |
| fire / emergency | 4,220 | 1 | **1** | 5 |
| crime / medium | 3,706 | 1 | **1** | 3 |
| accident / emergency | 685 | 1 | **1** | 2 |
| accident / medium | 440 | 1 | **1** | 4 |
| crime / high | 435 | 1 | **1** | 2 |
| accident / low | 284 | 1 | **1** | 1 |
| medical / low | 143 | 1 | **1** | 1 |
| crime / low | 30 | 1 | **1** | 1 |
| fire / low | 21 | 1 | **1** | 1 |

Under-dispatch rate at p90: **2.12%**. Most units ever sent to one incident: **5**.

### What this says about the current rule

`dispatch_policy.py::_fallback_ambulances` is hand-written:

```
n = 1 if victims <= 1 else ceil(victims / 2)
if severity == "critical": n += 1
```

A 4-casualty critical crash gets **3**. Real Delhi CATS sent **1**.

The rule was grounded on 31 July against 2,296 real crashes
(`scripts/ground_ambulance_rule.py`) and passed — but that test asked only *"would it have
carried everyone who needed carrying?"*, i.e. it tested **under**-provisioning, and found
2.5%. **Nobody tested the other direction.** That is the direction it is wrong in.

### This has NOT been put live, and that is deliberate

`call-agent/frontend/dispatch_policy.json` — the committed system-of-record — is untouched
and still holds the police-derived policy. Swapping a life-safety number from 3 to 1 on the
strength of one dataset is a decision for a person, not a consequence of an analysis. The
arguments on both sides:

- **For adopting 1:** it is what 59,241 real dispatches actually did, at p90, with no cell
  disagreeing.
- **Against:** CATS behaviour may reflect *fleet scarcity* rather than *clinical need* —
  sending 1 because 1 was free is not the same as sending 1 because 1 sufficed. This dataset
  cannot distinguish those, and §2 gives direct reason to think availability is the binding
  constraint on this fleet.

The second argument is strong enough that "the data says 1" should not be read as "1 is
correct". Recommendation: keep over-dispatching, and record *this* as the reason.

---

## 2. The travel-time model does not transfer to ambulances — recalibration refused

**Produced by** `coverage-optimizer/recalibrate_on_ambulances.py` (report-only unless
`--write`; `--write` was **not** passed).

The optimizer's travel model was fitted to **police** dispatch-to-on-scene times, because no
ambulance times existed when `step3_traveltime.py` was written. They exist now, and unlike
the police data they carry distance and time **on the same row** — so the fit can be done
per-incident instead of by quantile matching.

170,913 runs survive filtering (valid coordinates inside the Delhi bbox, positive response
time below the 99.9th percentile).

| | |
|---|---|
| Median incident → nearest station | **0.88 km** |
| Median response time | **16.12 min** |
| Median pre-travel delay (turnout) | **2.18 min** |

| Model | Turnout | min/km | Implied km/h | R² | Source |
|---|---|---|---|---|---|
| police (currently live) | 0.00 | 5.75 | 14.6 | **0.958** | 5,074 police times |
| ambulance / quantile-matched | 0.72 | 16.52 | 5.1 | **0.983** | 170,913 ambulance times |
| ambulance / direct per-row | 5.00 | 25.67 | 3.3 | **−0.017** | per-row paired |

**The direct fit is degenerate.** R² = −0.017 is worse than predicting the mean. `turnout`
is pinned at 5.00, the upper bound of its `[0, 5]` box. The implied speed is 3.3 km/h —
walking pace. Writing that into `build/` would have made the optimizer strictly worse while
looking like a data-driven upgrade, which is why it was not written.

### The methodological finding, which is the bigger one

Look at the two ambulance rows again. **Same data, same 170,913 runs.** Quantile matching
returns **R² = 0.983**. The per-row truth is **Pearson −0.0024** — no relationship at all.

Quantile matching sorts both series before regressing one on the other, so it measures how
well a line fits two sorted distributions. It returns ~0.98 on unrelated inputs.

**That is the method that produced the police model's `R² = 0.958`**, the headline evidence
in `coverage-optimizer/README.md` that the travel model works. It is not evidence that the
model *form* is right. The README already softened this to *"in-sample fit quality, not a
reproduction"*; this goes further — the statistic cannot distinguish a good model from no
model.

This does **not** show the police fit is wrong. Police data cannot pair distance and time per
incident, which is why quantile matching was used, and so the police model form remains
untested in either direction. What is now known is that its supporting statistic proves less
than it appeared to.

### What adopting it would have done to the headline numbers

For completeness, the effect on the 30-minute chain (`T_i = 30 − 10 on-scene − hospital leg`):

| Hospital scenario | Model | Median `T_i` | Uncoverable demand |
|---|---|---|---|
| all OSM hospitals (990) | police | 17.24 min | **0.00%** (0 of 174 zones) |
| all OSM hospitals (990) | ambulance | 2.71 min | **45.09%** (77 of 174) |
| emergency-capable (38) | police | 2.81 min | **42.78%** (74 of 174) |
| emergency-capable (38) | ambulance | −61.68 min | **93.94%** (163 of 174) |

These are reported to show what was declined, **not as findings**. They are the output of a
fit with negative R², so the right reading is "the ambulance calibration is unusable", not
"94% of Delhi is uncoverable".

---

## 3. Is it the geometry or the premise? — the base-inference test

**Produced by** `coverage-optimizer/infer_ambulance_bases.py`, output
`coverage-optimizer/build/ambulance_inferred_bases.csv`.

§2 left two explanations open, and they have opposite consequences:

- **(a) Wrong geometry.** Ambulances are not based at police stations, so the distance being
  measured starts from a point the vehicle never departed. The model form is fine; the input
  is wrong. **The optimizer is fixable.**
- **(b) Wrong premise.** Response time is dominated by dispatch and availability, not travel,
  so no distance measure will predict it. **The optimizer's premise is refuted.**

The log records where each ambulance *went*, never where it started. So a base is inferred
two independent ways per vehicle — geometric median (Weiszfeld) of all its incidents, and of
only its fastest decile of runs, the latter being much less contaminated by trips that began
elsewhere. Agreement between the two is the only available check.

### 3a. The call-sign prefixes are not locations

| Prefix | Vehicles | Runs | Median position | Spread |
|---|---|---|---|---|
| B | 106 | 61,038 | 28.6362, 77.2000 | **10.61 km** |
| W | 35 | 29,262 | 28.6351, 77.1611 | **10.53 km** |
| N | 30 | 23,378 | 28.6675, 77.1848 | **10.91 km** |
| S | 37 | 21,036 | 28.6134, 77.2152 | **9.60 km** |
| A | 31 | 18,112 | 28.6430, 77.2025 | **10.09 km** |
| E | 22 | 17,352 | 28.6503, 77.2400 | **8.31 km** |
| DL | 3 | 699 | 28.6257, 77.1828 | **10.27 km** |

`N`, `S`, `E`, `W` look like compass sectors. They are not. Every prefix sits within ~2 km of
every other — all central Delhi — each with ~10 km spread. They are fleet/operator codes.

### 3b. Individual vehicles roam citywide

262 of 267 vehicles have ≥50 runs and get a base estimate.

| | |
|---|---|
| Median spread of a vehicle's incidents about its own centroid | **9.29 km** |
| **Smallest** spread of any single vehicle | **5.29 km** |
| Largest | 13.91 km |
| Median gap between the two independent base estimates | **1.77 km** |

The 1.77 km agreement means the centroid is a *stable* estimate. The 9.29 km spread means
what it is stably estimating is the middle of Delhi, not a base. **No vehicle in the fleet
has a tight beat** — even the most localised one ranges over 5.3 km.

### 3c. The decisive test — still exactly zero

170,842 runs across 262 vehicles:

| Distance measure | Pearson | Spearman | Median km |
|---|---|---|---|
| Nearest police station (the old model) | **−0.0024** | +0.0099 | 0.88 |
| Inferred base — centroid | **−0.0077** | +0.0196 | 9.57 |
| Inferred base — fastest decile | **−0.0028** | +0.0313 | 9.87 |

And flat across the whole range:

| Distance from inferred base | n | Median response |
|---|---|---|
| 0.0 – 0.5 km | 528 | 15.8 min |
| 0.5 – 1.0 km | 1,413 | 16.0 min |
| 1.0 – 2.0 km | 5,016 | 16.2 min |
| 2.0 – 4.0 km | 14,249 | 15.9 min |
| 4.0 – 8.0 km | 43,882 | 15.7 min |
| 8.0 – 100 km | 105,754 | 16.3 min |

**A 0.5-minute spread across a 200× distance range.** Correcting the geometry made the
correlation slightly *more* negative, not less.

### Verdict: it was (b)

Ambulance response time in Delhi is dominated by dispatch and availability, not travel. That
is consistent with how these fleets actually operate — a vehicle is dispatched from wherever
it happens to be, typically after a hospital handover, not from a fixed station. The median
run begins 9.57 km from the vehicle's own centre of operations.

**The consequence for the optimizer is direct.** MEXCLP optimises where to *park* vehicles.
On 170,842 real runs, where a vehicle is does not measurably affect how fast it arrives. The
"static placement is worth ~26 points over random" result is a statement about *modelled*
coverage; against the only real ambulance outcome data in the project, that benefit is not
merely unvalidated — this data actively fails to support it.

---

## 4. Confounds not ruled out

These are stated because none of them can be closed without the data dictionary or whoever
owns the CATS export. Any one would change the reading above.

1. **What `LAT`/`LONG` marks.** Scene, caller, or receiving hospital. If it is the hospital,
   then the distance measured is not distance-to-scene and §3 tests the wrong quantity. The
   presence of a `Hospital Name` column alongside makes this less likely but does not settle it.
2. **What `Response time` is anchored to.** There is real variance in it — **p10 6.57, p50
   16.12, p90 36.42 min** — it simply is not distance. But whether the clock starts at call
   receipt, at dispatch, or at vehicle movement changes what "response" means.
3. **Static ≠ dynamic.** This refutes a *fixed-base* model. Dynamic repositioning could still
   matter, and this data cannot test it.
4. **Delhi ≠ everywhere.** Seven months of one city's fleet. The flatness may be a property of
   a saturated urban fleet rather than of ambulance dispatch in general.

---

## 5. What was deliberately not done

- **`build/` was not recalibrated.** `recalibrate_on_ambulances.py` requires `--write`; it was
  never passed. `build/` is byte-identical to its pre-7-August state except for one added file
  (`ambulance_inferred_bases.csv`). A full backup sits in `build.police-calibrated.bak/`.
- **The live dispatch policy was not changed.** See §1.
- **`FLEET_SIZE` was not changed** from 150 to 267. It is not load-bearing (`config.py:45-49`),
  and no run in the project covers a fleet that size — the sweep's top grid point is 100.
- **No published figure was retracted.** The 42.8% uncoverable, the 70-ambulance fleet and the
  26-point static-versus-random gap remain correct *as computations of a stated model*. What
  changed is the evidence for the model's premise, and that is recorded where each figure is
  claimed rather than by deleting the figures.

## 6. How to reproduce

```bash
python coverage-optimizer/recalibrate_on_ambulances.py
```

```bash
python coverage-optimizer/infer_ambulance_bases.py
```

Both are report-only by default and take several minutes each, dominated by reading the
30 MB workbook. Peak memory is roughly 1.5 GB — on this 7.4 GB machine, do not run them
concurrently with Ollama loaded.

## 7. Documents corrected because of this

| Document | What changed |
|---|---|
| `coverage-optimizer/README.md` | Top-level notice; provenance table row; the `R² = 0.958` evidence claim; zero-turnout note; two limitations added |
| `PROJECT_STATUS.md` | "No real ambulance data" limitation rewritten; optimizer headline results caveated |
| `PROJECT_STATUS_LIVE.md` | "No ambulance data anywhere" superseded; "say it exactly like this" guidance replaced; "closed as impossible" entry reopened |
| `docs/analysis-2026-07/FINDINGS.md` | Row 9.3 updated; this document linked |
| `docs/analysis-2026-07/scripts/ambulance_data_audit.py` | Docstring records that its conclusion was overturned by a later file |
| `docs/analysis-2026-07/scripts/ground_ambulance_rule.py` | Docstring records that the count can now be learned directly |
