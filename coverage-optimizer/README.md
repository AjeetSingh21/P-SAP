# Ambulance Coverage Optimizer

Positions and repositions an ambulance fleet across Delhi so that the whole
emergency chain — **ambulance to the scene, care at the scene, patient to
hospital** — completes within **30 minutes for 95% of demand**.

Run the steps in order. Each writes to `build/` and `figures/` and prints what it
found.

```
python step1_build_demand.py         # dispatch log   -> demand zones + hourly profile
python step2_fetch_hospitals.py      # OpenStreetMap  -> hospital locations
python step3_traveltime.py           # calibrate travel time, build the matrices
python step4_coverage_map.py         # is 30 min even achievable?   <- headline result
python step5_optimize.py             # fleet sweep + MEXCLP + the relocation frontier
python step6_why_relocation_fails.py # diagnose WHY relocation gains so little
```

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
| Ambulance fleet + bases | *no ambulance data exists in any source file* | **Synthesised — stated assumption** |

The source datasets contain **no ambulances and no hospitals at all**. Hospitals
are therefore sourced from OSM, and the fleet is synthesised onto the 174 police
stations as candidate bases. Both are design decisions, declared here rather than
buried.

### Why 47% of the dispatch log is dropped

The log has 139,685 rows, but only 66,974 carry a station *name* that can be
joined to coordinates; the rest carry a bare numeric code. Those rows are dropped,
not guessed at. The reconstructed per-station demand reproduces the independent
incident counts in `PSLL.xlsx` at **r = 1.0000**, which is what gives confidence
the join is right.

---

## The travel-time model, and the trap in it

`travel_minutes = turnout + 5.75 × straight-line km`, fitted to real Delhi data by
matching the distribution of *crash → nearest-station distances* against the
distribution of *observed dispatch → on-scene times*. It reproduces the observed
median response time of **6.0 minutes** exactly, at an implied road speed of
**14.6 km/h**.

**Trap 1 — queueing masquerading as travel.** The observed response times have a long
tail (p90 = 38 min) that distance cannot explain: time varies nearly twice as much as
distance. That tail is **queueing**, not travel — no unit was free. Fitting travel time
to the whole distribution would bake unit-unavailability into the travel matrix, and
MEXCLP *already* models unavailability through the busy fraction `q`, so the delay would
be **counted twice**. The fit therefore uses only the travel-dominated quantiles (≤ 0.60),
where implied minutes-per-km is flat. See `figures/calibration.png`.

**Trap 2 — the speed is biased LOW, and the bias is quantified.** The distance sample is
each crash's distance to its **nearest** police station, because the georeferenced crash
file carries no station attribution (the dispatch log has station names but no
coordinates, and the two are not joinable). But the responding van does not necessarily
come from the *nearest* station — so the measured distance is systematically **shorter**
than the trip actually driven, which inflates minutes-per-km and **understates the speed**.

This is not speculation: `kaggle/psap_coverage.py` builds a synthetic city with a *known*
true speed, and the nearest-centroid method recovers **14.7 km/h against a planted 25
km/h**, while measuring from each incident's *own* zone recovers **20.5 km/h**. So the
14.6 km/h reported here should be read as a **lower bound on the true speed**.

The direction matters and it is the safe one: understating speed means understating
reach, which means **understating coverage**. Every coverage figure in this report is
therefore *conservative*. If your data lets you attribute each incident to the unit that
actually served it, use that — `calibrate_travel_time()` does so automatically when a
zone column is present.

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

**70 ambulances reach the 95% target** — but only if every OSM hospital counts. Against
emergency-capable hospitals alone the target is **unreachable at any fleet size**; the
ceiling is 57.2%.

**Does hourly relocation help? Barely — and the reason is the interesting part.**

Re-optimising the fleet every 4 hours gains only **+0.15 to +0.34 points** at a fleet of
50, and 142 relocations a day buy almost nothing over zero. Two candidate explanations
were tested rather than assumed (`step6_why_relocation_fails.py`):

- *"Demand doesn't move, so there's nothing to chase"* — **refuted.** Delhi's demand map
  genuinely does shift: mean hour-to-hour spatial correlation is only 0.68, and just 2 of
  the top-20 busiest zones stay in the top 20 all day.
- *"Coverage saturates, so the optimum barely moves"* — **supported.** With `q ≈ 0.115`, a
  single ambulance in range already covers a zone with probability 0.885; the second adds
  only 0.10. The median zone is reachable from ~7 bases. So the placement that is best at
  04:00 is very nearly best at 21:00 too, *even though the demand map moved*.

The prediction that follows is falsifiable, and it holds: **relocation should pay under
scarcity and fade under abundance.** The measured headroom peaks at a fleet of 30
(+1.10 points) and falls to +0.11 by a fleet of 70.

Note what this does *not* say. Placement is not unimportant — the optimizer beats a
random sensible allocation by **26 percentage points**. Getting the *static* plan right is
worth ~26 points; *re-optimising it hourly* is worth ~0.3. The honest claim is therefore:

> Relocation only pays under scarcity. Once the fleet is large enough that coverage
> saturates, fleet size and hospital access dominate vehicle placement.

## Models implemented

1. **Static MEXCLP** (Daskin 1983) — park `p` ambulances once, maximising expected
   coverage `Σ d_i (1 − q^{k_i})`, with the hospital-aware `T_i` radii.
2. **Hourly MEXCLP** — re-solve per hour. This is the ceiling relocation could
   reach if moving vehicles were free.
3. **Multi-period relocation** (Schmid & Doerner 2010 structure) — chain the hourly
   plans with flow-conservation constraints and charge `β` per move. Sweeping `β`
   traces the **coverage vs relocations frontier**, which is the real answer to
   "minimal reallocation, maximum coverage".

Solved with PuLP + HiGHS (falls back to CBC). Everything runs on CPU and is
Kaggle-compatible.

## Known limitations

- Demand is aggregated to 174 station-centroids. Coarse zones systematically
  *overstate* coverage (the centroid is covered while the periphery is not).
- Travel time is straight-line × detour factor, not a road-network shortest path.
  Upgrading to an OSM road graph is the next accuracy win.
- The busy fraction `q` is a single system-wide constant, and MEXCLP assumes
  ambulance availabilities are independent. Both are known simplifications.
- Expected coverage is not the same as the 95th-percentile guarantee. The target
  must be verified in simulation, not read off the MEXCLP objective.
- OSM `emergency=yes` tagging in Delhi is patchy, so the 38-hospital scenario is a
  lower bound on real emergency capacity, and the 990 one is an upper bound. The
  truth is between them, which is why both are reported.
