# Agent 3 — a correctness pass over the coverage optimizer

*Design agreed 1 August 2026. Delhi-only scope.*

## Why this work

The optimizer has been described in the status documents as "connected and made honest,
not improved" since 28 July. Reading it produced a different diagnosis, and the difference
matters: **the analysis is sound; the claims made about that analysis have drifted from
what was actually computed.**

Three instances were found before this spec was written. All three were found by reading
rather than by running anything.

### Finding 1 — step 8 validates against the wrong quantity

`step8_queueing.py` models each police station as an Erlang-C queue and predicts the time
a call waits for a free vehicle: **0.2 minutes**. It then compares that against
`calibration.json`'s `queueing.mean_min` of **6.2 minutes**, reports
`relative_error: 0.968`, and tells the reader:

> Off by 97%. Either the 30-min service time is wrong, or units are not as station-bound
> as the 74% same-station rate implies.

Neither is the cause. The 6.2 minutes is the delay from call received to unit dispatched,
and `training-kit/calibrate.py` already ran a deliberate test to determine what that delay
*is*: it correlated the hourly delay against hourly call volume, obtained **r = +0.025**,
and concluded in the script's own words that this is "NOT queueing for a vehicle; it is
the fixed cost of a HUMAN processing the call."

That conclusion is the foundation of the whole project — it is why the Call Agent exists.
Step 8 then validates a queue-wait model against the number that was proven not to be
queue wait, and sends the reader to fix two things that are not broken. At 11% fleet
utilisation the model's 0.2 minutes is very likely correct.

**Blast radius: contained.** Checked on 1 August — no step 8 figure appears in
`PROJECT_STATUS.md`, `PROJECT_STATUS_LIVE.md` or `FINDINGS.md`. The fault lives inside
`coverage-optimizer/` only.

### Finding 2 — a real benefit stated as a meaningless percentage

Step 8 reports its reallocation result as mean wait falling `0.20 -> 0.00` minutes, a
"100% reduction, at zero cost", and recommends moving 132 of 817 units. That is a 100%
reduction of approximately nothing, presented as the headline.

The defensible finding sits immediately beside it and owes nothing to queueing theory: a
**28.3× workload imbalance**, with BINDA PUR's units handling 559.5 calls each against
TUGLAK ROAD's 19.8 (`real_fleet_results.json`).

### Finding 3 — committed results from two different generations

| Artifact | Written |
|---|---|
| All step 1–6 outputs | 2026-07-26 21:23 |
| `real_fleet_results.json` (step 7) | 2026-07-12 02:21 |
| `queueing_results.json` (step 8) | 2026-07-12 02:23 |

Step 7 reads `zones.csv`, `bases.csv` and `tt_base_to_zone.npy` — all three regenerated on
26 July, two weeks after step 7's results were written. Those results may still be
correct; nothing records which version of the inputs produced them, so there is no way to
tell without re-running.

This is structural rather than a one-off. Nothing in the pipeline records the provenance
of any result, so a stale result and a fresh one are indistinguishable on inspection.

## Scope

**In scope**

- A claims audit of all eight steps (`step1_build_demand` … `step8_queueing`).
- Repair of every claim the audit marks as failing.
- A provenance mechanism so finding 3 cannot recur silently.
- Re-running steps 7 and 8 so all committed results share one generation of inputs.

**Out of scope**, and deliberately so:

- Improving the optimizer's accuracy or changing any model.
- The OSM road-network upgrade the README names as "the next accuracy win".
- Re-running steps 1–6. Their outputs are already one consistent generation, and step 2
  fetches from OpenStreetMap over the network, so a re-run is only as reproducible as a
  third party's server on the day.
- Anything outside `coverage-optimizer/`, except correcting a headline claim in the status
  documents if the audit proves one wrong.

If the audit surfaces an accuracy problem, it is written down and left alone. This is a
correctness pass.

## Decisions taken

**The step 8 queue model stays, labelled honestly.** Delhi's data contains no measurement
of time spent waiting for a free vehicle, so the model cannot be validated against
anything. The model and its 0.2-minute prediction are kept; the false comparison is
replaced by a plain statement that no such measurement exists and the figure is therefore
a prediction, not a validated result.

Rejected alternatives: validating against station utilisation instead (tests a weaker
property than the model was built to predict), and deleting the model outright (discards
real work and the reason step 8 was written). Keeping it and declaring the limit matches
how the project already handles the ambulance data it does not have.

**The guard reports; it never repairs.** On finding a mismatch it prints and stops. It
does not re-run steps and does not delete results. This matches the FIR test's abort
guard, which stops and explains rather than attempting recovery. A tool that deletes
results because a fingerprint moved is the kind of helpfulness that costs someone four
hours.

## Deliverable 1 — the claims audit

For each step, in order 1 through 8:

1. Collect every claim the step makes — in its printed output, its module docstring, and
   the README section describing it.
2. Trace each claim to the code and data that produced it.
3. Assign one **claim verdict** (distinct from the provenance verdicts in deliverable 3):

| Claim verdict | Meaning |
|---|---|
| **Holds** | The claim says what was measured. |
| **Wrong quantity** | Describes one thing, measured another. Finding 1 is this. |
| **Overstated** | True, but stronger than the evidence carries. Finding 2 is this. |
| **Untraceable** | What produced it cannot be found. |

The output is a table of claim → source → verdict. It is exhaustive rather than clever;
all three known findings came from reading in exactly this way.

**Priority order.** Four optimizer claims have already reached `PROJECT_STATUS.md` and are
audited first:

1. 70 ambulances reach the 95% / 30-minute target (step 5).
2. 42.8% of demand uncoverable counting only the 38 `emergency=yes` hospitals (step 4).
3. Static placement worth ~26 points over random; hourly relocation worth ~0.3 (steps 5–6).
4. Travel time calibrated to the real median of 6.0 minutes, implied speed a proven lower
   bound (step 3).

Step 8's fault never leaked into that document — but that is known only because step 8 was
read. These four come from steps 3, 4 and 5, which have not been examined at all.

## Deliverable 2 — the repairs

Every failing claim is fixed at its source: the code that prints it, and
`coverage-optimizer/README.md` where it is repeated. The three known repairs:

- **Step 8's validation block** — replaced per the decision above.
- **Step 8's reallocation headline** — reframed on the 28.3× imbalance, which is
  measurable and real, rather than on a percentage of a near-zero wait.
- **Steps 7 and 8 re-run** — so every committed result shares one generation of inputs.

The audit is expected to add more. How many is unknown; establishing that is the point.

## Deliverable 3 — the guard

### What is recorded

Every step that writes a results file embeds a provenance block recording: the time it
ran, the script that produced it, the files it read, and the files it wrote. Each file is
identified by a **SHA-256 fingerprint of its contents** — the first 12 hexadecimal
characters, which is short enough to read in a diff and long enough that an accidental
collision is not a practical concern — plus its size in bytes.

**Fingerprints, not timestamps.** Copying a file changes its date but not its contents;
editing changes both. Dates record when something was touched, fingerprints record whether
it is the same thing. Finding 3 was invisible precisely because nothing compared contents.

### Covering the files that cannot hold a block

`build/` holds `.npy` matrices, `.csv` tables and `.log` files as well as `.json` results,
and only the JSON files can carry an embedded block. Each step's results file therefore
also lists the other files that step wrote, making it the manifest for that step's whole
output. The checker verifies those recorded outputs too. No sidecar files, nothing
uncovered.

### The checker

One command walks `build/` and prints a verdict per results file:

```
result                        step    inputs   verdict
optimizer_results.json        step5     4/4    CURRENT
real_fleet_results.json       step7     1/3    STALE — tt_base_to_zone.npy changed
queueing_results.json         step8     0/1    UNSTAMPED
```

| Provenance verdict | Meaning |
|---|---|
| **CURRENT** | Every recorded input still matches its fingerprint. |
| **STALE** | An input changed since this result was produced. The changed file is named. |
| **UNSTAMPED** | No provenance block. We do not know. |
| **MISSING INPUT** | A file this result depended on is gone. |

Exit status is non-zero if anything is not CURRENT, so the check can gate a commit later
if that is ever wanted.

**UNSTAMPED is load-bearing.** Every existing result lacks a block. The checker must not
read "no information" as "fine" — that is the exact failure that let a two-week-old result
sit beside fresh ones looking identical. It reports what is true, which is that we do not
know, and stops reporting it once the step is re-run.

### Footprint

Three small files inside `coverage-optimizer/`: one that produces and verifies stamps, one
that runs the check across the folder, and one standalone test (see Verification). Plus
one added call in each step that writes results. Standard library only — `hashlib` and
`json`. No new dependencies.

## Verification

This project has no test framework. Its checks are standalone scripts printing a plain
verdict (`stress_test` reports 28/28, `cue_safety` reports PASS). What is added follows
that pattern.

**The guard's own check** — a standalone script printing `8/8 PASS`, run on temporary
files so it never touches real results:

1. Fresh stamp, checked immediately → CURRENT.
2. An input's contents change → STALE, and the changed file is named.
3. An input is deleted → MISSING INPUT.
4. A results file with no block → UNSTAMPED.
5. A recorded output is deleted → reported, not silently passed.
6. A file's timestamp changes but its contents do not → still CURRENT. This case is what
   proves the fingerprint decision; a date-based design fails it.

**The work as a whole is done when:**

- The guard's check passes 8/8.
- The checker reports CURRENT for every results file — nothing STALE, nothing UNSTAMPED.
- Every claim in the audit table carries a verdict, and every failing claim has either a
  fix or a written reason it cannot be fixed.
- Steps 7 and 8 have been re-run and their new numbers explicitly compared against the old
  ones.

## Risks and caveats

**Re-running steps 7 and 8 may change their numbers.** They will be computed against
inputs regenerated on 26 July. Whether the results move is unknown. If they do, that is a
finding and is reported as one — including in the status documents if any published figure
is affected — not smoothed over.

**The audit may find more than three problems.** The scope commits to fixing what it
finds, so the size of deliverable 2 is not fully known in advance. If the count is large
enough to change the shape of the work, that is raised before fixing rather than absorbed
silently.

**The audit cannot prove absence.** It establishes that every claim examined either holds
or has been corrected. It does not prove no further problems exist, and the written record
should not imply otherwise.

## Where the findings are recorded

- Fixes at the source: the step scripts and `coverage-optimizer/README.md`.
- The audit itself as a new numbered section in `docs/analysis-2026-07/FINDINGS.md`, where
  this project keeps measured findings.
- Any affected headline number corrected in `PROJECT_STATUS.md`, with the superseded value
  called out rather than quietly replaced — the convention already used for the Bengaluru
  comparison on 1 August.
