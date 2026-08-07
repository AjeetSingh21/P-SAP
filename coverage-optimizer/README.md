# Ambulance Coverage Optimizer

Positions and repositions an ambulance fleet across Delhi so that the whole
emergency chain — **ambulance to the scene, care at the scene, patient to
hospital** — completes within **30 minutes for 95% of demand**.

*Revised 2 August 2026, after every claim in this file was checked against the code and
the artifacts that produce it (`docs/analysis-2026-07/FINDINGS.md` §8). No computed figure
changed. Where a sentence changed, the wording it replaced is quoted in italics beside it
rather than quietly dropped.*

> ### ⚠ Read this before trusting any number below (7 August 2026)
>
> Every result in this README was produced **before** real ambulance data existed in the
> project. It now does — `datasets/ambulance-2018.xlsx`, 170,913 usable Delhi CATS runs
> carrying a coordinate and a response time on the same row — and it does not support the
> model this optimizer is built on.
>
> | | |
> |---|---|
> | Response time vs. distance from nearest station | **Pearson −0.0024** |
> | Response time vs. distance from the vehicle's own inferred base | **Pearson −0.0077** |
> | Median response, 0.5 km away | **16.0 min** |
> | Median response, 8–100 km away | **16.3 min** |
>
> Ambulance response time in Delhi is flat in distance. It is dominated by dispatch and
> availability, not travel. MEXCLP optimises *where vehicles park*, so the quantity this
> tool improves is one this data cannot show to matter.
>
> The numbers below are **not withdrawn and not wrong as computed** — they remain a correct
> analysis of a stated model. What has changed is the evidence for the model's premise. The
> measurement, the two hypotheses tested, and the confounds that remain open are in
> [`docs/analysis-2026-07/AMBULANCE_2018_FINDINGS.md`](../docs/analysis-2026-07/AMBULANCE_2018_FINDINGS.md).
> `build/` is unchanged, and deliberately so.

Run the steps in order. Each writes to `build/` and `figures/` and prints what it
found.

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

*This list previously stopped at step 6. Steps 7 and 8 exist and run; they were simply
undocumented. Their results files (`build/real_fleet_results.json`,
`build/queueing_results.json`) are deliberately excluded from the repository for privacy —
see `.gitignore`.*

Steps 5 and 6 default to the CBC solver. It is slower than HiGHS but runs as a separate
process and hands its memory back after every solve; HiGHS solves in-process, and across
the dozens of solves in the fleet sweep its buffers accumulate until the OS kills the run
with no traceback. On a machine with RAM to spare, `--solver highs` is faster.

---

## The idea that makes this tractable

The benchmark spans two legs — base → scene, then scene → hospital — and the
classical covering models (MCLP, MEXCLP, DSM) only handle one.

But the second leg **does not depend on which base the ambulance came from**. So
it can be folded into a per-zone time budget:

```
T_i  =  30 min  −  on-scene care  −  travel(zone i → its nearest usable hospital)
```

`T_i` is the time an ambulance has to *reach* zone `i` and still finish the whole
chain in 30 minutes. A zone is covered by base `j` exactly when
`travel(j → i) ≤ T_i`.

On-scene care is a fixed **10 minutes** (`config.py` → `ON_SCENE_MIN`). It is an
assumption, not a measurement, and it drives the headline 42.8% below as directly as
the 30-minute budget does — which is why it is given here as a number rather than left
as a symbol.

The two-leg problem has now collapsed into an ordinary covering problem with **a
different radius for every zone** — and every classical model works on it
unchanged. Where `T_i ≤ 0`, the standard is unattainable no matter where the fleet
parks.

---

## What the data actually is

Being precise about this matters more than any modelling choice, because the
credibility of every number downstream rests on it.

| Layer | Source | Real or synthesised |
|---|---|---|
| Demand — where and when calls happen | 2018 Delhi dispatch log, 66,974 georeferenced calls | **Real** |
| Zone geometry | 174 police stations with lat/lon (`PSLL.xlsx`) | **Real** |
| Response times (calibration target) | 5,074 dispatch→on-scene durations | **Real** |
| Incident geography | 2,270 georeferenced fatal crashes | **Real** |
| Hospitals | OpenStreetMap (`amenity=hospital`) | **Real, external** |
| Ambulance fleet + bases | *no ambulance data existed when this was built; `datasets/ambulance-2018.xlsx` now exists and refutes the substitution* | **Synthesised — assumption now contradicted** |

The source datasets used to build this contain **no ambulances and no hospitals at
all**. Hospitals are therefore sourced from OSM, and the fleet is synthesised onto the
174 police stations as candidate bases. Both are design decisions, declared here rather
than buried.

> **⚠ Superseded, 7 August 2026.** `datasets/ambulance-2018.xlsx` — 170,913 usable real
> CATS ambulance runs with coordinates and response times — arrived after everything in
> this README was computed. It does not merely fill the gap in this row; it **contradicts
> the assumption the row declares**. Ambulances are not based at police stations, they are
> not based anywhere fixed, and their response time does not vary with distance at all.
> The travel-time model below, the `T_i` budgets, the 42.8% uncoverable figure and the
> fleet sweep all inherit that. Full measurement and method:
> [`docs/analysis-2026-07/AMBULANCE_2018_FINDINGS.md`](../docs/analysis-2026-07/AMBULANCE_2018_FINDINGS.md).
> **Nothing in `build/` has been changed** — see §"What was deliberately not done" in that
> document for why adopting the ambulance calibration would make the model worse, not better.

### Why 52% of the dispatch log is dropped

The log has 139,685 rows, but only 66,974 carry a station *name* that can be
joined to coordinates; the rest carry a bare numeric code. Those rows are dropped,
not guessed at. 66,974 of 139,685 is **47.95% kept, so 52.05% dropped**. The
reconstructed per-station demand reproduces the independent incident counts in
`PSLL.xlsx` at **r = 1.0000**, which is what gives confidence the join is right.

*This heading read "Why 47% of the dispatch log is dropped". 47% is the share the
join keeps, not the share it discards — the heading stated the complement of its
own paragraph. The 66,974 and the 139,685 were always right.*

---

## The travel-time model, and the trap in it

`travel_minutes = turnout + 5.75 × straight-line km`, fitted to real Delhi data by
matching the distribution of *crash → nearest-station distances* against the
distribution of *observed dispatch → on-scene times*. The fitted model's median response
time is **6.04 minutes** against the log's observed **6.0**, at an implied road speed of
**14.6 km/h**.

That agreement is **in-sample fit quality, not a reproduction**. The median is quantile
0.50 and the fit minimised over every quantile up to 0.60, so the median is one of the
points being fitted. Nothing is held out, and nothing here tests the model on data it
has not seen.

*This previously read "It **reproduces** the observed median response time of 6.0 minutes
**exactly**". The numbers were right; "reproduces … exactly" claimed a validation the fit
does not perform. `step3_traveltime.py` now prints the same comparison under IN-SAMPLE
FIT rather than VALIDATION.*

> **⚠ The `R² = 0.958` above is weaker evidence than it looks — measured, 7 August 2026.**
> Quantile matching sorts both series before regressing one on the other, so it returns a
> near-perfect R² even when the two variables have **no per-row relationship at all**. This
> is not a theoretical worry: on `datasets/ambulance-2018.xlsx`, where distance and time sit
> on the *same row* and can be checked directly, the quantile-matched fit returns
> **R² = 0.983** while the true per-row Pearson correlation is **−0.0024**. Same data, same
> method, and the statistic is ~0.98 on inputs that are unrelated.
>
> So `R² = 0.958` measures how well a line fits two sorted distributions. It is **not**
> evidence that the model *form* — time rising with distance — is correct. That form has now
> been tested directly for ambulances and fails; see
> [`docs/analysis-2026-07/AMBULANCE_2018_FINDINGS.md`](../docs/analysis-2026-07/AMBULANCE_2018_FINDINGS.md).
> It remains untested for police vehicles, because the police data cannot pair the two
> quantities per incident — which is the reason quantile matching was used in the first place.

The fitted `turnout` is **zero** — 6.6 × 10⁻²² minutes, which is the lower bound of the
`[0, 5]` box the fit was constrained to, so the fit wanted a negative turnout and was
stopped at zero. The model carries no mobilisation time at all. The term is written into
the formula above because it is in the code, not because it does any work.

*Real ambulances record a median **pre-travel delay of 2.18 minutes** on 170,913 runs
(`Pre-travel delay (in secs)`, measured 7 August 2026). Every modelled ambulance run in
this project therefore omits roughly two minutes of mobilisation that really happens.*

**Trap 1 — queueing masquerading as travel.** The observed response times have a long
tail (p90 = 38 min) that distance cannot explain: time varies nearly twice as much as
distance. That tail is **queueing**, not travel — no unit was free. Fitting travel time
to the whole distribution would bake unit-unavailability into the travel matrix, and
MEXCLP *already* models unavailability through the busy fraction `q`, so the delay would
be **counted twice**. The fit therefore uses only the travel-dominated quantiles (≤ 0.60),
where implied minutes-per-km is flat. See `figures/calibration.png`.

**Trap 2 — the speed is biased LOW, and the direction is argued rather than measured.**
The distance sample is each crash's distance to its **nearest** police station, because
the georeferenced crash file carries no station attribution (the dispatch log has station
names but no coordinates, so the two are not joinable). But the responding van does not
necessarily come from the *nearest* station — so the measured distance is systematically
**shorter** than the trip driven, which inflates minutes-per-km and **understates the speed**.
That much follows from how the sample is built: nearest ≤ own, on every single row.

What is **not** established is the *size* of the bias. `kaggle/psap_coverage.py` builds a
synthetic city with a *known* true speed, and its source comment at `:509-515` records
that the nearest-centroid method recovers **14.7 km/h against a planted 25 km/h** — a 41%
error. That figure lives in a code comment. No build artifact stores it, so it cannot be
re-checked without re-running that module against a synthetic city.

*This paragraph previously said "the bias is quantified", and carried a second figure —
"measuring from each incident's own zone recovers 20.5 km/h" — from which it concluded
that 14.6 km/h is a **lower bound** on the true speed. The string "20.5" appears nowhere
in this repository outside that one sentence: no script computes it, no artifact stores
it, and the module it was attributed to records only the 14.7-against-25 result. It is
withdrawn as unreproducible, and the lower-bound claim it supported is withdrawn with it.*

So: 14.6 km/h is more likely to understate the true speed than to overstate it, and the
direction is the safe one — understating speed means understating reach, which means
**understating coverage**. The coverage figures in this report are conservative in
*direction*; by how much is not measured here. If your data lets you attribute each
incident to the unit that actually served it, use that — `calibrate_travel_time()` does
so automatically when a zone column is present.

---

## The headline result

Whether Delhi can meet a 30-minute standard at all depends on which hospitals are
counted as able to receive an emergency patient:

| Hospitals counted | Median `T_i` | Zones uncoverable | Demand uncoverable |
|---|---|---|---|
| All 990 OSM `amenity=hospital` | 17.2 min | 0 of 174 | 0% |
| Only the 38 tagged `emergency=yes` | 2.8 min | **74 of 174** | **42.8%** |

If only emergency-capable hospitals count, **43% of Delhi's demand cannot meet the
30-minute chain wherever the fleet parks.** That is a hospital-siting problem, not
a fleet-positioning problem, and no relocation optimizer can close it. The
optimizer's job is to maximise coverage of the demand that *is* attainable.

---

## The second result: how many ambulances, and does relocation help?

**How many ambulances does Delhi need?** Sweeping the fleet size (and recomputing the
busy fraction `q` at each size, so a small fleet is correctly penalised for being
busy):

| Fleet | Coverage (all hospitals) | Coverage (emergency-capable only) |
|---|---|---|
| 20 | 60.8% | 32.6% |
| 30 | 78.2% | 44.1% |
| 50 | 94.6% | 54.0% |
| **70** | **98.8%** | 56.4% |
| 100 | 99.9% | 57.2% |

**70 is the smallest fleet size *tested* that clears 95%** — and only if every OSM
hospital counts. The grid swept is `[5, 10, 15, 20, 25, 30, 40, 50, 70, 100]`
(`step5_optimize.py:301-302`). Fleet 50 already reaches 94.57% and fleet 70 reaches
98.77%, so the true minimum lies somewhere in (50, 70] and **nothing between 51 and 69
was ever run**. The quantity is also MEXCLP *expected* coverage, which is not the
95th-percentile guarantee the target names — see "Known limitations".

Against emergency-capable hospitals alone the target is **unreachable at any fleet
size**; the ceiling is 57.2%.

*This previously read "70 ambulances reach the 95% target", which reads as the smallest
fleet that meets the standard. It is the smallest on a ten-point grid, with a 20-vehicle
gap below it and a 30-vehicle gap above. The 70 and the 98.8% are unchanged; what they
support is not.*

**Does relocating through the day help? Barely — and the reason is the interesting part.**

Re-optimising the fleet gains almost nothing at a fleet of 50, on either schedule that
was actually run:

| Schedule | Headroom over the static plan | Source |
|---|---|---|
| every 4 hours (step 5, six blocks) | **+0.15 points** | `optimizer_results.json` → `relocation.headroom_points` = 0.1525 |
| every hour (step 6, 24 periods) | **+0.34 points** | `relocation_diagnosis.json` → `headroom_by_fleet`, fleet 50 = 0.3450 |

*This previously read "Re-optimising the fleet **every 4 hours** gains only +0.15 to
+0.34 points at a fleet of 50". The two ends of that range are two different computations
on two different schedules — the +0.34 is hourly, not four-hourly — so quoting them as one
range attributed an hourly result to a four-hourly one. Both figures are unchanged.*

And 142 relocations a day buy almost nothing over zero. Two candidate explanations were
tested rather than assumed (`step6_why_relocation_fails.py`):

- *"Demand doesn't move, so there's nothing to chase"* — **refuted.** Delhi's demand map
  genuinely does shift: mean hour-to-hour spatial correlation is only 0.68, and just 2 of
  the top-20 busiest zones stay in the top 20 all day (`build/relocation_diagnosis.json`).
- *"Coverage saturates, so the optimum barely moves"* — **supported.** With `q ≈ 0.115`, a
  single ambulance in range already covers a zone with probability 0.885; the second adds
  only 0.10. The median zone is reachable from ~7 bases. So the placement that is best at
  04:00 is very nearly best at 21:00 too, *even though the demand map moved*.

The prediction that follows is falsifiable, and it holds: **relocation should pay under
scarcity and fade under abundance.** The measured hourly headroom peaks at a fleet of 30
(+1.10 points) and falls to +0.11 by a fleet of 70 (`relocation_diagnosis.json` →
`headroom_by_fleet`).

Note what this does *not* say. Placement is not unimportant — the optimizer beats a
**uniform-random** allocation by **26 percentage points**. Getting the *static* plan right
is worth ~26 points against that baseline; *re-optimising it hourly* is worth ~0.3.

Be precise about what the baseline is, though. It draws bases uniformly from all 174
candidates using no demand information whatsoever (`step6_why_relocation_fails.py:118-130`),
so 26 points is an **upper bound** on the optimizer's advantage, not a measurement of it —
a demand-proportional placement, the obvious competent naive baseline, was never run. Step 7
makes the same point from the other direction: measured against Delhi's *real* deployment
rather than a random one, the static gain is **+0.09 points**, and it falls to zero by the
widest radius tested.

*This previously read "beats a **random sensible** allocation". The baseline is not
sensible — it is uniform over every base in the city and knows nothing about where the
calls are. The 26.17 points is unchanged; what it is 26 points better than is.*

The honest claim is therefore:

> Relocation only pays under scarcity. Once the fleet is large enough that coverage
> saturates, fleet size and hospital access dominate vehicle placement.

## The third result: the one fleet in the data that is real (steps 7 and 8)

Everything above optimises a **synthesised** ambulance fleet, because no ambulance data
existed in any source file when steps 1–6 were built. Steps 7 and 8 turn to the one
deployed fleet the data contained at the time: Delhi's police MPV units — **817 units across 165 stations**
(`training-kit/build/calibration.json`), of which **814 across 164 bases** survive the
join from unit records to station coordinates by name, against **137,791** January-2019
dispatches.

**Step 7 — what MEXCLP says about a real deployment.** At a 6-minute radius the actual
deployment already covers **99.91%** of demand and the optimal one covers 100.00%: a gain
of **+0.09 points** for moving 265 of 814 units, falling to **exactly zero** by a
12-minute radius.

That near-perfect coverage is **structural, not impressive**. Zones and bases are the same
174 points, so a unit parked at station *j* reaches zone *j* in zero minutes and every
staffed station covers itself. It is also the reason the ~26-point static-versus-random
gap from step 6 does not appear here: against a real deployment rather than a uniform-random
one, there is almost nothing left to win.

The finding that does survive is not a coverage number at all. It is the **workload
imbalance**: the busiest station handles **559.5 calls per unit** against **19.8** at the
idlest — a **28.3× spread** across a fleet that is already on the road. That is counted
from the log; no model is involved.

**Step 8 — each station as its own queue.** MEXCLP treats the fleet as poolable: any base
inside the radius may serve any zone. Step 8 tests the opposite premise — that units are
bound to their beat, so a station's calls are answered by that station's vehicles — and
models the system as **165 Erlang-C queues**, one per station, assuming 30 minutes busy
per call.

The premise rests on `calibration.json`'s **74% same-station dispatch rate**, and that
figure deserves its caveat: it is computed over the **2,848 rows** that carry an arrival
time, which is **2.1%** of the 137,791-row log. It is a property of that subsample, not a
measured property of Delhi dispatches in general.

The model predicts a mean wait for a free unit of **0.2 minutes**, and levelling the
allocation takes it to 0.0 by moving 132 of 817 units.

**This model is not validated, and this data cannot validate it.** At roughly 11% fleet
utilisation, a near-zero wait is exactly what queueing theory should say — the number is
unsurprising rather than wrong. But Delhi's data contains **no measurement of how long a
call waits for a free vehicle**, so there is nothing here to check it against. An earlier
version compared it against `calibration.json`'s 6.2-minute figure and reported a 97%
error; that figure is the *call received → unit dispatched* delay, which
`training-kit/calibrate.py` established is human call processing rather than queueing
(its correlation with call volume is r = +0.025). The comparison was a category error and
has been removed. `queueing_results.json` now records `validation.comparable: false` and
the reason, in place of the old `relative_error`.

For the same reason, the reallocation result is **not** "a 100% reduction in wait". A fall
from 0.20 to 0.00 minutes is a 100% reduction of something already negligible. The finding
is the imbalance above, and it does not depend on the queue model at all.

## Models implemented

1. **Static MEXCLP** (Daskin 1983) — park `p` ambulances once, maximising expected
   coverage `Σ d_i (1 − q^{k_i})`, with the hospital-aware `T_i` radii.
2. **Per-period MEXCLP** — re-solve independently for each period of the day. This is
   the ceiling relocation could reach if moving vehicles were free. Step 5 runs six
   four-hour blocks by default (`--periods`, choices 4/6/8/12/24); step 6 runs all 24
   hours. Those are the two schedules behind the +0.15 and +0.34 above.
3. **Multi-period relocation** (Schmid & Doerner 2010 structure) — chain the per-period
   plans with flow-conservation constraints and charge `β` per move. Sweeping `β`
   traces the **coverage vs relocations frontier**, which is the real answer to
   "minimal reallocation, maximum coverage".
4. **Erlang-C per station** (step 8) — the fleet as one queue per station rather than
   one pool, on the real police deployment. Reported as a prediction: it is not
   validated, and this data cannot validate it (see step 8 above).

Solved with **PuLP + CBC by default**; `--solver highs` selects HiGHS instead, and either
falls back to the other if the preferred one is unavailable (`step5_optimize.py:67-90`).
Everything runs on CPU and is Kaggle-compatible.

*This previously read "Solved with PuLP + HiGHS (falls back to CBC)", which is backwards
and contradicted the paragraph at the top of this same page. CBC is the default, for the
memory reason given there.*

## Are these results still current? (`check_build.py`)

Every step stamps its results file with a `provenance` block recording **which input files
it read and what each one contained** — the first 12 hex characters of each file's SHA-256,
plus its size. `check_build.py` re-fingerprints those inputs and reports whether they still
match:

```
provenance of 8 results in coverage-optimizer/build

  result                        step        inputs   verdict
  ----------------------------------------------------------------
  feasibility.json              step4          3/3   CURRENT
  optimizer_results.json        step5          5/5   CURRENT
  queueing_results.json         step8          1/1   CURRENT
  real_fleet_results.json       step7          4/4   CURRENT
  relocation_diagnosis.json     step6          5/5   CURRENT
  step1_summary.json            step1          2/2   CURRENT
  step2_summary.json            step2            -   CURRENT
  traveltime_params.json        step3          4/4   CURRENT

  Every result matches the inputs recorded for it.
```

**A fresh clone will not reproduce this.** This sample was captured on a machine holding the
private source data; a fresh clone is missing two categories of it and will legitimately see
a different result. The source spreadsheets (`PSLL.xlsx`, `Delhi_Accident_2018_data.xlsx`,
`Police Data_Delhi.xlsx`) live under `text-analyzer/Data/`, which `.gitignore` excludes, so
`step1_summary.json` and `traveltime_params.json` will report **`MISSING_INPUT`** and the
command will **exit 1**. Separately, `real_fleet_results.json` and `queueing_results.json`
are themselves excluded for privacy, so a clone sees six rows, not eight. Neither the
`MISSING_INPUT` verdicts nor a shorter table on a fresh clone means the guard is broken — it
is the privacy trade-off working as intended. The check is only fully meaningful on a
machine that also holds the private source data.

Four verdicts:

| Verdict | Meaning |
|---|---|
| **CURRENT** | every recorded input, and every other file the step wrote, is still byte-for-byte what it was when the result was produced |
| **STALE** | an input changed after the result was written — or one of the step's own outputs did. The result no longer describes what is on disk |
| **UNSTAMPED** | there is no provenance block at all. This is "we do not know", which is never the same as "fine" |
| **MISSING_INPUT** | a file the result depended on is gone, so the claim cannot be checked at all |

Exit status is 0 only when every result reads `CURRENT`, so this can gate a commit if that
is ever wanted. It **reports and stops** — it never re-runs a step and never deletes
anything. Deciding what to do about a stale result is a person's job.

**Fingerprints, not dates.** Copying a file changes its modification date but not its
contents; editing changes both. A date tells you when a file was touched; a fingerprint
tells you whether it is the same file.

**The incident that prompted it.** On 1 August `build/` held results from two generations
sitting side by side, indistinguishable on inspection: steps 1–6 written on 26 July,
steps 7 and 8 on 12 July — with step 7 reading three files that had been regenerated in
between. The stored numbers may well have been right, but **nothing recorded which inputs
produced them**, so there was no way to find out short of re-running everything. (That is
exactly what was eventually done: steps 7 and 8 reproduced their two-week-old values
exactly, so the damage was zero — but that was unknowable beforehand, which is the whole
point. See `docs/analysis-2026-07/results/optimizer_rerun_2026-08-02.md`.)

`step2_summary.json` shows no input count because step 2's input is the Overpass API or a
cache of it, neither of which is a file in this repository; its `source` field records
which was used.

## Known limitations

- Demand is aggregated to 174 station-centroids. Coarse zones systematically
  *overstate* coverage (the centroid is covered while the periphery is not).
- Travel time is straight-line × detour factor, not a road-network shortest path.
  Upgrading to an OSM road graph is the next accuracy win.
- The detour factor 1.4 is **assumed**, not calibrated. The fit cannot separate detour
  from speed, so the factor is fixed at a standard urban value and the speed is derived
  against it (`step3_traveltime.py:133-136`). Change the assumption and the 14.6 km/h
  moves with it.
- The fitted turnout time is **zero** — the model has no mobilisation delay at all,
  because the fit wanted a negative one and was stopped at the boundary.
- The busy fraction `q` is a single city-wide number at any one time. It is recomputed
  per fleet size and per period, but never per zone or per station, and MEXCLP further
  assumes ambulance availabilities are independent. Both are known simplifications.
- Expected coverage is not the same as the 95th-percentile guarantee. The target must be
  verified in simulation, not read off the MEXCLP objective — which is what the headline
  "95% at fleet 70" does.
- **The fleet sweep is a coarse grid**, `[5, 10, 15, 20, 25, 30, 40, 50, 70, 100]`. The
  smallest fleet reaching 95% is reported from that grid, so it is an upper bound on the
  true minimum: nothing between 51 and 69 has ever been run.
- The **26-point** optimizer-over-random advantage is measured against a uniform-random
  baseline that uses no demand information. It is an upper bound on the optimizer's value;
  no competent naive baseline (e.g. demand-proportional placement) has been measured.
- `FLEET_SIZE = 150` in `config.py` has **no source anywhere in this repository**. It is a
  round number, not a documented figure for any real Delhi fleet. The fleet-size sweep is
  what the coverage results actually rest on.
  *A real figure now exists: `datasets/ambulance-2018.xlsx` records **267 distinct ambulance
  call-signs** operating in Delhi over the covered period. `FLEET_SIZE` has not been changed
  to match — it is not load-bearing (see the comment at `config.py:45-49`), and the sweep's
  top grid point is 100, so no run in this README covers a fleet of that size.*
- **The central premise — that where a vehicle parks determines how fast it arrives — is
  unsupported by the only real ambulance outcome data in the project.** On 170,842 real runs,
  distance from a vehicle's own inferred base to the incident correlates with response time
  at **Pearson −0.0077**; response stays flat at ~16 minutes from 0.5 km to 100 km. MEXCLP
  optimises placement, and placement does not measurably move the outcome this data records.
  This is the most serious limitation on the list and it postdates every result above:
  [`docs/analysis-2026-07/AMBULANCE_2018_FINDINGS.md`](../docs/analysis-2026-07/AMBULANCE_2018_FINDINGS.md).
- **Step 8's queue model is unvalidated** and cannot be validated with this data — there is
  no measurement of how long a call waits for a vehicle. Its 0.2-minute prediction is
  reported as a prediction.
- OSM `emergency=yes` tagging in Delhi is patchy, so the 38-hospital scenario is a
  lower bound on real emergency capacity, and the 990 one is an upper bound. The
  truth is between them, which is why both are reported.
- **The provenance guard (`check_build.py`) fingerprints a step's input *files*, not the
  step's own code.** If `step5_optimize.py` changes but the files it reads do not,
  `optimizer_results.json` still reads `CURRENT`. That is exactly the shape of row 5.5 in
  the 2026-08-01 audit — a result left behind by a superseded version of the step that wrote
  it — which the guard as built would not have caught; that row was found by comparing key
  names, not by the guard. Constants in `config.py` are inputs in substance (they shape what
  a step computes) but are not files on their own, so they are likewise unfingerprinted.

*Nothing came off this list. The 2026-08-01 claims audit
(`docs/analysis-2026-07/FINDINGS.md` §8) resolved none of the five limitations that were
already here; it added the six new ones and sharpened two of the originals. One further
limitation — the provenance guard's own blind spot, above — was added during this branch's
final review, after the audit closed.*
