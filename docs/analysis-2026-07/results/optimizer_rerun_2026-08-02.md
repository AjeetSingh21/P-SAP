# The optimizer re-run — 2 August 2026

All eight steps re-run in order on this machine, offline, under the new provenance guard.
This is the comparison the correctness pass promised: every published figure, before
against after.

**The headline: nothing published moved.** One figure changed, it was never published, and
its old value came from code that no longer exists.

*(The plan named this file `optimizer_rerun_2026-08-01.md`. The run crossed midnight; the
date here is the date it actually ran.)*

## How it was run

```
python step1_build_demand.py … step8_queueing.py
```

Steps 1–8 in order, CBC solver (the default), exit 0 throughout. Step 2 served
`hospitals.csv` from cache and did not touch the network, so nothing here depended on a
third party's server.

## Every published figure, before and after

| Published figure | Before | After | Moved? |
|---|---|---|---|
| Uncoverable demand, all 990 hospitals | 0.0000% | 0.0000% | no |
| Uncoverable demand, 38 emergency-capable | 42.7763% | 42.7763% | no |
| Fleet reaching 95%, all hospitals | 70 | 70 | no |
| Fleet reaching 95%, emergency-capable | unreachable | unreachable | no |
| Optimizer over random placement | 26.1677 points | 26.1677 points | no |
| Mean hour-to-hour spatial correlation | 0.6819 | 0.6819 | no |
| Calibrated median response time | 6.0000 min | 6.0000 min | no |
| Implied effective speed | 14.5988 km/h | 14.5988 km/h | no |
| Real fleet: units / bases / calls | 814 / 164 / 137,791 | 814 / 164 / 137,791 | no |
| Real fleet: workload imbalance | 28.3× | 28.3× | no |
| Busiest and idlest station | BINDA PUR 559.5 · TUGLAK ROAD 19.8 | identical | no |
| Queue model's predicted wait | 0.2 min | 0.2 min | no |

**Not a single published number changed.** Two independent runs, two weeks apart, on
partly regenerated inputs, agreeing to four decimal places.

## The one figure that moved

| | Before | After |
|---|---|---|
| `optimizer_results.json` → `relocation.headroom_points` | **0.5398** | **0.1525** |

This is the finding the audit predicted, now confirmed. That file could not have been
produced by the current `step5_optimize.py`: its `relocation` block used keys the code no
longer writes (`busy_fraction`, `coverage_hourly_ideal` against today's
`busy_fraction_by_period`, `coverage_periodic_ideal`), and `build/step5_run.log` — sitting
in the same folder with the same timestamp — printed `HEADROOM available to relocation
+0.15 points` while the JSON beside it stored 0.5398.

The re-run resolves the contradiction in favour of the log. The stored figure was a fossil
of an earlier, hour-based version of the step; the current period-based code gives 0.1525,
which is the 0.15 the log always said.

**It was never published.** `PROJECT_STATUS.md`'s "hourly relocation is worth ~0.3" comes
from `relocation_diagnosis.json`'s per-fleet headroom table, which is unchanged and still
correct. `README.md`'s "+0.15 to +0.34 points" was already quoting the log rather than the
stale JSON. So no document needs correcting for this — but the file and its log now agree,
which they did not before.

## What the staleness turned out to cost: nothing

The audit found `real_fleet_results.json` and `queueing_results.json` were written on
12 July while every input step 7 reads had been regenerated on 26 July. Nothing recorded
which inputs produced them, so the risk could not be quantified — only named.

It can now. Re-computed against the current inputs, **step 7 and step 8 reproduce exactly**:
same 814 units across 164 bases, same 137,791 calls, same busy fraction 0.1138, same 28.3×
imbalance, same coverage and 265 units moved at radius 6, same 0.2-minute predicted wait,
same zero overloaded stations and 0.376 peak utilisation.

The regeneration on 26 July had produced byte-identical inputs, so the two-week-old results
were right all along. That is the honest outcome: **the exposure was real and the damage was
zero.** The point of the guard is that this was previously unknowable without doing exactly
what we just did.

## A number that stopped being untraceable

`README.md` claims "just 2 of the top-20 busiest zones stay in the top 20 all day". That
figure existed only inside `spatial_stability.json`, which no script wrote. Step 6 now
computes it, and it comes out **2** — matching the orphan file it replaced. The claim was
true; it simply had no producer. It has one now.

## Provenance, after

```
provenance of 8 results in coverage-optimizer/build

  result                        step        inputs   verdict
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

Eight results, not the nine before: `spatial_stability.json` was deleted as a superseded
duplicate. `step2_summary.json` shows no inputs because step 2's input is the Overpass API
or a cache of it, neither of which is a file in this repository — its `source` field
records which was used.

## Two limits of this comparison, stated rather than buried

1. **The baselines for `real_fleet_results.json` and `queueing_results.json` are recorded
   values, not preserved files.** Both are excluded from the repository by `.gitignore`
   because they hold per-station tables derived from the private dispatch log, so no
   committed copy existed to diff against; and both were overwritten on disk by
   verification runs earlier in this branch. Their "before" column comes from figures read
   out of those files and recorded during the audit, which is weaker evidence than a file
   diff. Every other row in this document is a true before-and-after of committed content.

2. **Identical output does not prove identical code paths.** It proves the numbers agree.
   Steps 1–6 were re-run from the same source spreadsheets, so agreement is expected; it
   is confirmation, not independent replication.
