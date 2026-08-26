# PSAP — Measured findings, 27–28 July 2026

Every number below was measured on this machine and names the file it came from.
Scripts are in `scripts/`, raw outputs in `logs/`, result files in `results/`.

> **Later finding, 7 August 2026 — [`AMBULANCE_2018_FINDINGS.md`](AMBULANCE_2018_FINDINGS.md).**
> Real Delhi CATS ambulance data arrived after this document was written. It overturns two
> conclusions recorded here: that no ambulance dispatch data exists anywhere (§ the ambulance
> audit), and that `FLEET_SIZE` has no real-world referent (row 9.3 — it is **267**). It also
> shows that quantile-matched R², used throughout the optimizer's calibration, returns ~0.98
> on variables with zero correlation. Read that document alongside §8 and §9 here.

Hardware everything was measured on: **AMD Ryzen 7 4700U, 7.4 GB RAM, no CUDA GPU**,
Windows 11. That matters — it is the constraint that shaped every decision here.

---

## 1. Model selection for Agent 1

### Speed and memory, measured (`scripts/ceiling.py`, `scripts/warm.py`)

| Model | RAM (Ollama) | Warm speed | Per call |
|---|---|---|---|
| gemma3:1b | 880 MB | 24.5 tok/s | 7.2 s |
| gemma3:4b | 2.9 GB | 8.6 tok/s | 13.7 s |

Rule derived from these two points: **≈0.75 GB per billion parameters at 4-bit.**
Ceiling on an 8 GB laptop is a 4B; 3B is the comfortable maximum; 7B+ will not fit.

**Cold-start caveat, and it is large.** The first 4B measurement was 145 s per call
because the model was being paged from disk. Warm it is 13.7 s. Ollama evicts an idle
model after five minutes, so *every* call after a pause paid a 16–31 s reload. Fixed by
setting `keep_alive: "30m"` in the request payload (`streamlit_app.py`).

### Accuracy on the 30-call benchmark (`results/e2e_*_report.json`)

| Model | Task success | Field accuracy |
|---|---|---|
| gemma3:1b (5 prior runs) | 0.367 – 0.467 | 0.819 |
| llama3.2:3b | 0.500 | — |
| qwen2.5:3b | 0.533 | — |
| **gemma3:4b** | **0.633 (×3 runs, identical)** | **0.871** |

The 4B was run three times and produced **0.633 / 0.633 / 0.633** — fully deterministic
at temperature 0, which makes it reproducible for a report.

Per-field, 1B → 4B: location **0.467 → 0.900**, type 0.867 → 0.900,
services 0.967 → **1.000**, victims 0.933 → 0.800, severity 0.767 → 0.733.

`qwen2.5:3b` scored well overall but **0.467 on victims** — it miscounts casualties.
Disqualifying for an ambulance system regardless of its headline number.

### A bug this uncovered

The app asks Ollama for the tag `gemma3:7b`. On this machine that tag pointed at the
**1B weights**, while `gemma3:4b` sat unused on disk. Every "Gemma 3" number in the
project was therefore produced by the 1B.

`setup.ps1` had `if ($models -notmatch 'gemma3:7b') { ollama cp ... }` — it checked only
that the tag *existed*, so a stale alias was never corrected. Now compares digests.

---

## 2. Does Agent 1 need an Indian-language model? — No

20 identical incidents from the benchmark, rewritten in Hinglish, labels unchanged
(`scripts/make_hinglish.py`, `results/hinglish_calls.xlsx`). 5 in Devanagari, 15 romanised.

| Model | Language | Valid JSON | Location found | Type correct |
|---|---|---|---|---|
| 1B | English | 100% | 85% | 20/20 |
| 1B | Hinglish | 100% | 90% | **15/20** |
| 4B | English | 100% | 100% | 20/20 |
| 4B | Hinglish | 100% | 100% | **17/20** |

Zero failures, no crashes, Devanagari handled. Location extraction did not degrade.
Understanding of *what happened* costs 15 points on the 4B.

**Conclusion: Sarvam is not required.** Sarvam's open models are either too large
(30B ≈ 17 GB, 105B far more) or a base model that cannot follow instructions at all
(Sarvam-1, 2B) and would need fine-tuning this laptop cannot perform.

Caveats: 20 calls is small (each error = 5 points); the English arm scored 100% and is
a ceiling, not a triumph; the Hinglish was synthetically authored, keeping English place
names, so it is a fair but gentle test.

---

## 3. Agent 2 — the severity finding

### The evidence (`scripts/deep3.py`, `deep4.py`)

From the 2018 Delhi call log, split by severity into three disjoint files
(zero overlap between them, verified):

| Severity | Incidents | Vehicles sent | Got exactly 1 | Got 2+ |
|---|---|---|---|---|
| ACCIDENT | 83,939 | 1.17 | 85.3% | 14.7% |
| ACCIDENT WITH INJURY | 30,622 | 1.28 | 78.3% | 21.7% |
| **ACCIDENT FATAL** | 1,135 | **1.91** | **42.2%** | **57.8%** |

The shipped policy sent **1 for all three** (`has_severity: false`).

### The 91 raw categories carry more (`scripts/deep2.py`)

| Category | Vehicles | n |
|---|---|---|
| FIRING | 2.91 | 81 |
| RAPE | 2.30 | 96 |
| STABBING | 2.21 | 287 |
| FIRE MAJOR | 2.20 | 616 |
| ROBBERY | 2.00 | 998 |
| FIRE MINOR | 1.59 | 93 |
| ACCIDENT WITH INJURY | 1.35 | 2,245 |
| ACCIDENT | 1.24 | 6,585 |

FIRE MAJOR vs FIRE MINOR, ACCIDENT vs ACCIDENT WITH INJURY — real dispatchers
distinguished these. Collapsing 91 categories into 4 types discards it.

### Result of the change

| | Before | After |
|---|---|---|
| Policy cells | 4 (type only) | **13 (type × severity)** |
| Under-dispatch vs real dispatchers | 14.03% | **11.35%** |
| Stress test | 28/28 | **28/28** |
| Benchmark task success | 0.633 | **0.633 (no regression)** |
| Dispatch F1 on ground truth | 1.000 | **1.000** |

The benchmark scores *which services* are sent; this change affects *how many*.
No movement was the expected and correct outcome.

**Open decision:** p75 leaves 11.35% under-dispatched; p90 cuts it to 2.9% but sends
57,165 surplus vehicles. The codebase's own rule — severity may only raise, never
lower — argues for p90. This is a safety judgement, not a technical one.

---

## 4. Problems found in existing data

### 4.1 The allocator was trained on the wrong target

`resource-allocation/DATA/FIR_Dataset.xlsx` (154 rows) was **generated by Gemini 2.5
Flash** from the 154 Delhi FIRs — see `datasets/Firs/Untitled0.ipynb`. Its
`Incident_Description` is a Gemini rewrite "in first responder view", not real text.

Its `Vehicles_Assigned` column mixes two incompatible things:

| Content | Rows |
|---|---|
| Real emergency vehicles (PCR, CATS, ERV, Ambulance) | 35 (23%) |
| **Civilian vehicles that crashed** (bus, truck, motorcycle + number plates) | 65 (42%) |
| Blank | 7 |

`benchmark_finetuned_fir.py` trains and scores against this column. Ground truth for
row 1 is *"Haryana Roadways Volvo Bus, HR-55Q-3911"* — the bus that hit the pedestrian.

This is more serious than the documented `sample1000` leak: that inflated a score,
this teaches the wrong question.

### 4.2 The override log is synthetic

`call-agent/frontend/overrides/overrides.jsonl` — 199 rows, **all 199 with the identical
reason string**, operator `unknown`, all escalated. Generated test data.
`PROJECT_STATUS.md` cites this mechanism as the route to full automation.

### 4.3 Response times measure three different things

*Re-measured 30 July from the timestamps themselves — `scripts/response_time_columns.py`.
The source spreadsheet's column headings are shifted relative to their contents, so
heading names cannot be trusted. Two figures below correct earlier estimates.*

| | What it is | Median | Filled |
|---|---|---|---|
| **A -> B** | call answered -> vehicle assigned — the *human processing gap* | **3.97 min** | 79.8% |
| **B -> C** | vehicle assigned -> vehicle reaches scene — *the real response time* | **7.78 min** | **2.1%** |
| **D -> E** | DCR raised -> local police station arrives — *not a response time* | **58.23 min** | 95.9% |

**Corrections to what was written here before:** B->C is **7.78 min**, not "5–6", and is
**2.1%** filled, not 5%. Its mean is 23.88 min and p90 is 63.88 — a long tail the median
hides, so quote the median with the p90 beside it.

**The trap:** the column that is nearly always populated (D->E) is the one you least
want. Quoting it as response time overstates the real figure **7x**.

**Nothing in the codebase makes that mistake.** `baseline.py`'s headline reproduces
exactly — A->B median 3.97 min over 110,556 calls, against its claimed 3.97 over 109,945.
That figure is the *human processing gap the agent removes*, not how long help takes to
arrive, and `baseline.py` says so in its own docstring. The optimizer calibrated on B->C.

---

## 5. Dataset inventory — all of it

Three call logs, **434,278 real incidents** total.

### Usable

| Dataset | Size | Use |
|---|---|---|
| `call_flow_feb2019` | 204,549 incidents, 97 categories, 196 stations | largest; zero overlap with jan2019 |
| 2018 severity split | 115,696 incidents | **Agent 2 counts** |
| `jan2019` | 114,033 incidents, 91 categories | fine-grained counts |
| 154 Delhi FIRs | 154 | **real Hindi test set for Agent 1** |
| `Police Data_Delhi` | 2,296 crashes 2016–18 | casualties + GPS, human-entered |
| `coverage-optimizer/build/*` | 174 zones, 174 bases, 990 hospitals | Agent 3 |

### Not usable, and why

| Dataset | Reason |
|---|---|
| `FIR_Dataset.xlsx` | wrong target (§4.1) |
| `call_log_2019_challan` (15,601) | no vehicle column at all |
| ~~566 Bengaluru FIR PDFs~~ | ~~Kannada, non-Unicode font — mojibake~~ **WRONG — see §5.1** |
| `datasets/Firs` PDFs | Assam (Dispur) and Rajasthan (Bhangarh) — other states, unprocessed |
| `accident_details_1` (46,536) | only 12% Devanagari, 13,672 duplicates, no labels |
| `audio_transcriptions` (707) | US 911, no labels, many are error strings |
| `sample1000` / `sample500` | identical files; documented label leak |

### 5.1 The Bengaluru FIRs are usable — this document was wrong

*Corrected 31 July, `scripts/bengaluru_fir_extract.py`.*

The 500 Bengaluru FIRs (Peenya 257, R.T Nagar 101, malleswaram 80, Rajajinagar 62) were
written off above as unreadable mojibake. Probed directly, 20 files across all four
stations:

| | |
|---|---|
| files that failed to open | **0** |
| scanned images (no text layer) | **0** |
| mojibake characters | **0** |
| genuine Kannada Unicode characters | **21,227** |

The real fault is narrower and was mis-described. The Kannada extracts with **broken
vowel signs and conjuncts** — "ಪಪಥಮ ವರರಮಮನ" where the page reads "ಪ್ರಥಮ ವರ್ತಮಾನ".
Consonants survive; diacritics do not. So the *narrative* is degraded and cannot test
reading comprehension. But each FIR also carries ~500 characters of clean Latin.

Across all 500, field reliability:

| Field | Filled |
|---|---|
| legal sections (IPC 279 / 337 / 338) | **99.6%** |
| report date | 99.6% |
| **occurrence date** | 99.6% |
| vehicles named (e.g. `KA04JD0081`) | 45.2% |
| distance/bearing from station | 16.2% |

**279 labelled road-accident records**, against 154 for Delhi.

Two reasons this matters more than the count suggests:

1. **A second city.** Every measurement in this project is Delhi. Nothing currently
   distinguishes "the system works" from "the system fits Delhi."
2. **The severity ranges are complementary.** Delhi is 68% fatal (105/154). Bengaluru is
   **2% fatal** (11), 22% hurt (112), 56% rash-only (279) — these are traffic-court FIRs.
   Together they span the range; separately each is skewed.

   > **Correction.** This originally read "0% fatal". The check tested for the literal
   > string `304A`; Bengaluru writes the section `304(A))`, so all 11 fatal records were
   > missed and a confident zero was published. Now matched as a pattern. A substring test
   > on a legal citation is a silent zero waiting to happen — citation format varies by
   > state, by clerk and by form, and a miss looks exactly like an absence.

### 5.2 Agent 1 works outside Delhi

*Measured 31 July, `scripts/bengaluru_agent1_test.py`, 2h 51m over the 112 Bengaluru FIRs
carrying IPC 337/304A — records where somebody was certainly hurt.*

| | Delhi (154) | **Bengaluru (112)** |
|---|---|---|
| Language | Hindi + English | **Kannada** |
| Source | clean HTML | **PDF, broken vowel signs** |
| Valid schema | 100% | **100%** |
| `type == accident` | 96% | **96%** |
| Location found | 100% | **100%** |

It scores *the same* on the city it was not built around, in a script it was not tuned
for, from a worse source format.

*Delhi read 92% in this table until 1 August, when the full 154-report re-run on the
fixed cue list returned 148/154. The 92% was a pre-fix run being compared against a
post-fix Bengaluru run; level is the correct comparison, not higher.*

Severity tracked the incident rather than defaulting: **107 `high`, 5 `critical`** on an
injury-only set, against mostly `critical` on Delhi's 68%-fatal set.

Stable across all four stations — Peenya 76/79, R.T Nagar 10/11, Rajajinagar 10/10,
Malleswaram 12/12. The 4 misreads are all `crime`-instead-of-`accident`, the same failure
mode as Delhi's remaining 6, which makes it a known cross-city pattern rather than a
Delhi artefact.

**This is the claim the project could not previously make**: that the result is not an
artefact of the data it was developed on.

The mojibake description does apply, correctly, to the **bhangarh / Dispur** PDFs
("ÿđĂđ", "ĺćđáĂá"). That is most likely where the confusion came from.
| `accident_conversations_200` | 80% repeated-opening rate — templated |
| `Delhi_Accident_2018_data` + 3 variants | same 115,696 incidents as the 2018 split |

### The 154 Delhi FIRs in detail (`scripts/fir_full.py`)

2013–2015, 11 North Delhi stations. **100% code-mixed Hindi–English.**
Mean 5,142 chars, 1,476 Devanagari. 83% name a hospital or MLC. 154/154 have an address.

Severity from **legal sections**, not from the text: FATAL 105 (s.304A ×104, s.304 ×26),
injury 47 (s.337 ×81), grievous 2 (s.338 ×5).

Leakage check — the labels are *not* copied from the narrative:

| Label | narrative says "dead/मृत" | says "hurt/घायल" |
|---|---|---|
| FATAL | 86% | 50% |
| injury | 2% | 89% |

14% of fatal cases never state death in the text, so the model must reason. Unlike
`sample1000`, narrative and section were written independently about the same event.

---

## 5b. Agent 1 on 154 REAL Delhi FIRs — and the Hindi cue collision it exposed

Run: `scripts/fir_agent1_test.py`, results `results/fir_agent1_results.csv`.
154 real Delhi Police accident FIRs, 2013–2015, 100% code-mixed Hindi, ~5,000 chars each.
4.3 hours on this laptop (~97 s per document).

### Result

| Check | Result |
|---|---|
| Emitted valid schema on 5,000 chars of Hindi | **153/154 (99%)** |
| Found a location | **153/154 (99%)** |
| Type = `accident` | **105/154 (68%)** ← the problem |
| Severity: ranks FATAL above injury-only | +0.08 — **effectively no discrimination** |

The single failure was an HTTP timeout, not a model error.

### The bug this found — आग / आगे

41 of 154 real road-accident FIRs were typed **`fire`**.

Cause: `_TYPE_CUES["fire"]` contained the bare Devanagari word **`"आग"`** (*aag*, fire).
The collision is **आगे** (*aage*, "ahead/forward") — आग plus a vowel sign, and completely
ordinary language in any collision account:

> "ट्रक के **आगे** चल रहा था" — was moving **ahead** of the truck
> "बस को थोडा **आगे** जाकर रोक दिया" — stopped the bus a little **ahead**

Across the 154 real FIRs: **39 contain आगे, only 2 contain आग.**

Two things made this invisible until now:

1. `_pin_type` checks `fire` **first** and returns immediately, so one spurious match
   overrides the model's own answer and every other cue.
2. `_starts_word` anchors at the START only — deliberately, because Hindi verbs inflect
   at the end and the stem cues depend on it. But आगे *begins* with आग, so the anchor
   passes. The `aag`/*maagne* collision already noted in `_exact_present` was a **prefix**
   collision; this is a **suffix** one, and start-anchoring is blind to it.
3. `cue_safety.py` scans English ASR degradation, so it could never have surfaced this.

**In deployment this dispatches a fire engine to a road accident** — wrong vehicle, and
the ambulance potentially deprioritised.

### The fix

Bare `"आग"` replaced with phrases — `"आग लग"`, `"आग लगी"`, `"में आग"`, `"आग बुझ"`,
`"आगजनी"` — which is the discipline the rest of that list already used for English
(*"phrases only, never the bare words fire/burning"*) and for romanised Hinglish
(`"aag lag"`, `"aag bhad"`, never bare `"aag"`). Devanagari was the one line that
had escaped it.

| | Before | After |
|---|---|---|
| Type = `accident` on 154 real FIRs | 105 (68%) | **142 (92%)** |
| Typed `fire` | **41 (27%)** | **1 (1%)** |

*A later fix — the four Devanagari spellings of "accident", plus `crush injur` — took the
same test to **148/154 (96%)**, confirmed by a full re-run on 1 August. The 142 above is
the gain attributable to the* aag/aage *fix alone, which is why it is left as it stands.*

Verified deterministically on all 154 (no model needed — the cue ladder is deterministic),
plus 4/4 "ahead" sentences no longer trigger fire and 6/6 genuine fire sentences still do.
Gates after the change: **stress_test 28/28**, **cue_safety PASS** (5,000 degraded
transcripts, zero type corruptions).

### What this does NOT show

Severity discrimination on real Hindi was poor *at the time of this finding*: FATAL 2.39
vs injury 2.32 on a 0–3 scale. The model rated almost everything `high` (97) or
`critical` (56) — it read *that something serious happened*, not *how* serious.

**Resolved by the severity fix.** On the 1 August re-run the same measure is FATAL 2.85
vs injury-only 2.34, a gap of +0.51: 85% of the 105 fatal reports rated most urgent
against 34% of the 47 injury-only ones. That figure has now been produced by two separate
full runs. The distribution is still only `critical` (105) and `high` (49) — it never
reaches for `low` or `medium` on an FIR — but the ordering is real.

And an FIR is written by an officer afterwards, not spoken by a caller in distress. This
measures reading Indian emergency Hindi; it does not measure handling a panicked call.

---

## 6. Signals found but not yet used

| Signal | Evidence |
|---|---|
| **Pedestrians die, drivers survive** | drivers: 973 fatal / 1,890 unhurt · passengers & pedestrians: **1,544 fatal / 130 unhurt** |
| Station load is wildly uneven | busiest 3,629 calls/month, quietest 1, across 196 stations |
| ~~Reachability never reaches Agent 2~~ **Built 28 July** | `fleet_dispatcher.py` now requires and loads both `zone_hospital_time.csv` and `time_budget_Ti.npy` (see §7 item 3) |
| **Time of day does not matter** | day 1.17 vehicles vs night 1.19 — tested and rejected |

---

## 7. What is still not done

*Reviewed 1 August. Three items on this list had been finished days earlier and were
still being reported as open — they are struck through rather than deleted, so the record
shows what was actually closed and when.*

1. **Ambulance counts are not learned and cannot be.** All 918 vehicles across
   434,278 incidents are police vans. Zero ambulance dispatches recorded anywhere.
   The ambulance rule stays hand-written, and that must stay disclosed. *Still true —
   but since 31 July the rule is validated against the casualty counts of 2,296 real
   Delhi crashes (2.5% under-provision), so it is hand-written and grounded rather than
   hand-written and asserted.*
2. **Fire engine count is always 1** — a rule, not learned. *Still true, and checked on
   31 July: it genuinely cannot be grounded from the data available.*
3. ~~**Agent 3 → Agent 2 handoff is not built.**~~ **Built 28 July.** The two answers now
   meet before anything is decided: if an incident needs 3 ambulances and 1 can reach it,
   the system sends 1 and calls a human, and records "needed 3, sent 1, short 2" rather
   than quietly lowering the requirement.
4. ~~**The 91 categories are still collapsed** to 4 types × 4 severities.~~ **Resolved as
   designed, 30 July.** The dispatch policy is keyed on type *and* severity, so a shooting
   (`crime|critical`) draws 3 vans and a robbery (`crime|high`) draws 2. The collapse was
   the complaint; keying on both is the answer to it.
5. ~~**The p75/p90 decision is open.**~~ **Decided 30 July — p90.** Under-dispatch falls
   from 11.4% to 2.9%, paid for by over-sending on 73% of calls. Built, installed, 28/28
   dispatch tests pass.

~~**What genuinely remains**, beyond 1 and 2 above: the 167 no-injury Bengaluru records have
never been run. Every measurement here tests whether the system recognises an emergency;
none tests whether it declines to call a non-emergency one.~~

**Run 8 August 2026, and the system failed it.** 158 no-injury Bengaluru FIRs: the ambulance
was correctly withheld on only **48/158 (30%)**, with 110 crews dispatched to a drunk-driving
checkpoint. Extraction was not at fault — it set the injury flag correctly 158/158. The
dispatch gate never read it, because `"ambulance" in services` derives from incident *type*
and short-circuited the injury check. The gate was rebuilt over 8–9 August so that only an
explicit `False` withholds, and the measured stand-down then fell to **17/157 (11%)** — the
original 30% had been withholding on a signal that was never earned. See the dated header of
`PROJECT_STATUS.md`, which is the authority on where this stands.

*This paragraph is struck through rather than deleted because it was still being read as an
open task three weeks after the work closed. It is the same failure mode §7's own preamble
describes: items finished days earlier and still reported as open.*
---

## 8. The optimizer claims audit

*Written 1 August 2026. Reading only — no step script was re-run and no code was changed.*

The optimizer's analysis is sound. What drifted is the sentences written about it. Every
factual claim the eight steps make — in what they print, in their module docstrings, and
in the matching sections of `coverage-optimizer/README.md` — was put to one question:
**does this sentence describe the thing that was actually computed?** Each claim was then
traced to the line that produces it and checked against the value stored in `build/`.

**56 claims examined: 55 were checked against a repo artifact and given a verdict — 29
hold, 26 do not. One further claim (row 3.7) cites an external source with no artifact
anywhere in this repository; it is recorded below but excluded from these counts as not
checkable in-repo, rather than counted as a failure.**

| Verdict | Meaning | Count |
|---|---|---|
| **Holds** | says what was measured | **29** |
| **Overstated** | true, but stronger than the evidence | **12** |
| **Wrong quantity** | describes one thing, measured another | **8** |
| **Untraceable** | cannot find what produced it | **6** |
| *Not checkable in-repo* | *external claim, no repo artifact to check it against — excluded from the counts above* | *1* |

Four of the 26 were known before this audit began. **Twenty-two are new.**

*A note on the vocabulary.* These four verdicts were written for numeric claims. A handful
of the claims below are not numeric — a cross-reference to the wrong step, a solver named
backwards. Where that happens the verdict is applied to the factual content of the
sentence, and **Wrong quantity** is used for "states something other than what is the
case". This is a stretch of the word and is flagged rather than hidden.

---

### 8.1 The four claims that already reached the published report

These come first because they are the only optimizer claims a reader outside this
repository has seen. All four live in `PROJECT_STATUS.md`.

| # | Claim (`PROJECT_STATUS.md`) | Produced by | Value actually stored | Verdict |
|---|---|---|---|---|
| P1 | "70 ambulances reach the 95% / 30-minute target" (:119) | `step5_optimize.py:359-362` | `optimizer_results.json` → `scenarios[0].fleet_for_95pct` = **70**; `coverage_of_city` at 70 = **0.9877** | **Overstated** |
| P2 | "42.8% of demand is uncoverable at any fleet size" with 38 `emergency=yes` hospitals (:120-121) | `step4_coverage_map.py:61` | `feasibility.json[1].pct_demand_uncoverable` = **42.7763**, `n_uncoverable_zones` = 74 of 174, `n_hospitals` = 38 | **Holds** |
| P3 | "Static placement is worth ~26 points over random; hourly relocation is worth ~0.3" (:122-124) | `step6_why_relocation_fails.py:225`, `:159-161` | `relocation_diagnosis.json` → `optimizer_advantage_points` = **26.1677**; `headroom_by_fleet` fleet 50 = **0.3450**, fleet 30 = **1.0977**, fleet 70 = **0.1123** | **Holds** |
| P4 | "Travel time is calibrated to the real log's median 6.0 min; the implied speed is a proven *lower bound*" (:125-126) | `step3_traveltime.py:99-163` | `traveltime_params.json` → `response_median_min` = **6.0**, `model_predicted_median_min` = **6.0389**, `effective_speed_kmh` = **14.5988**. No lower-bound quantity is stored at all. | **Overstated** |

**P1 — why Overstated.** Two separate reasons, either sufficient.

1. 70 is the smallest fleet **on the tested grid**, not the smallest fleet. The grid is
   `[5, 10, 15, 20, 25, 30, 40, 50, 70, 100]` (`step5_optimize.py:300-301`). Fleet 50
   reaches 94.57%, fleet 70 reaches 98.77%. The true minimum lies somewhere in (50, 70]
   and was never searched. The code's own comment at `:358` says "smallest fleet meeting
   the 95% target", which is true only of the grid.
2. The quantity is MEXCLP **expected** coverage. `README.md:196-197` states the objection
   itself: *"Expected coverage is not the same as the 95th-percentile guarantee. The
   target must be verified in simulation, not read off the MEXCLP objective."* The
   published claim reads it off the MEXCLP objective. The caveat was in the README and
   was dropped on the way to the report.

**P3 — why it holds.** `PROJECT_STATUS.md` says "over random", which is precisely what was
measured. The README's wording of the same result does not hold — see row 6.6.

**P4 — why Overstated.** The first half is right: "calibrated to" is the correct verb,
because the median sits at quantile 0.50, inside the fitted window of ≤0.60. The second
half has no artifact behind it. `traveltime_params.json` stores nothing about a lower
bound. The supporting argument lives entirely in `README.md:96-104`, and of its two
numbers, one is a source comment and the other exists nowhere — see rows 3.5 and 3.6. The
*direction* of the bias argument is sound (nearest ≤ own distance, so minutes-per-km is
inflated and speed understated); the word **proven** is not earned.

---

### 8.2 Settled: what `volume_swing: 5.25` actually is

`build/spatial_stability.json` records `volume_swing: 5.2509047044632196`, while
`PROJECT_STATUS.md:33` says call volume swings **10.8×** across the day and
`training-kit/calibrate.py:265` refers to a **10.9×** swing. Nothing said whether these
were the same quantity. They almost are.

**5.25 is the city-wide peak-hour / quiet-hour call-volume ratio of the 2018 optimizer
demand map.** Reproduced exactly from `build/demand_hourly.csv`: summing `rate_per_hour`
across all 174 zones gives **11.926 calls/hour at 21:00** and **2.271 calls/hour at
04:00**; 11.926 ÷ 2.271 = **5.2509047044632196**, digit for digit the stored value. It is
the same figure `step1_build_demand.py:193-197` prints as "peak/quiet ratio", and the
24-period form of the `volume` array `step6_why_relocation_fails.py:70-75` builds. It is
**not** a per-zone quantity.

**10.8 is the same quantity on a different dataset.** From
`training-kit/build/calibration.json` → `queueing.by_hour_calls`: the Jan-2019 dispatch
log's 109,945 rows peak at **9,102 calls at 22:00** and bottom out at **843 at 05:00**;
9,102 ÷ 843 = **10.797**, i.e. the published 10.8×.

So: **one quantity, two logs.** 5.25× is the 2018 accident dispatch log (66,974
georeferenced calls, the optimizer's own demand map); 10.8× is the Jan-2019 full dispatch
log (109,945 rows carrying a valid call-received-to-dispatched delay). Neither document
says which log it is quoting, which is the whole reason the two numbers looked like a
contradiction. They are not in conflict and neither is wrong.

**But `calibrate.py`'s 10.9× is.** Its comment at `:265-267` says "the 10.9x swing between
04:00 and 22:00". Against the file that script itself writes, the max/min ratio is
**10.80** (the quiet hour is 05:00, not 04:00), and taken literally as 04:00 vs 22:00 it
is **10.75**. Neither is 10.9. `PROJECT_STATUS.md`'s 10.8 is the correct figure; the
comment that appears to source it is not. Verdict on the comment: **Wrong quantity**.

**One further note on 5.25.** `step5_optimize.py:407` states it correctly — "Delhi's call
volume swings 5.25x between 04:00 and 21:00", right down to the two hours. But the code
two lines later aggregates the day into six four-hour blocks, and the swing the relocation
model actually sees is **3.0×** (`build/step5_run.log`: "call rate varies 3.7 to 11.3 per
hour (3.0x)"). The comment describes the input series; the model consumes a flattened
version of it.

---

### 8.3 The full audit, step by step

#### Step 1 — demand

| # | Claim | Where | Checked against | Verdict |
|---|---|---|---|---|
| 1.1 | "The dispatch log (139,685 rows) … georeferences 66,974 of the calls, covering 174 of the 175 stations" | `step1` docstring:12-16 | `step1_summary.json`: 139,685 / 66,974 / 174 zones | Holds |
| 1.2 | "peak/quiet ratio … **(this is why hourly relocation is worth doing)**" | `step1:193-197` | The ratio (5.25×) is right. The conclusion is refuted by this project's own steps 5 and 6: hourly relocation is worth **+0.15 to +0.34 points**. | **Overstated** |
| 1.3 | "reproduces the independent incident counts in `PSLL.xlsx` at r = 1.0000" | `README:73-74`, `step1:164-168` | Recomputed from `build/zones.csv`: r = **0.99999289** (rounds to 1.0000). Not stored in `step1_summary.json`. | Holds |
| 1.4 | "**Why 47% of the dispatch log is dropped**" | `README:68` | 66,974 / 139,685 = **47.95%**, which is the share **kept**. The share dropped is **52.05%**. The heading states the complement of what it means. | **Wrong quantity** |
| 1.5 | "real response times: n=5,074 median 6.0 min p90 38.0 min" | `step1:201-208` | `step1_summary.json` ✓. Note: this is the C−B column after dropping ≤0 and ≥180 min; §4.3 of this document re-measured the same B→C interval unfiltered at median **7.78** / p90 **63.88**. The filter is stated in code and the stored values match it. | Holds |

#### Step 2 — hospitals

| # | Claim | Where | Checked against | Verdict |
|---|---|---|---|---|
| 2.1 | "990 hospitals after deduplication, 38 tagged `emergency=yes`" | `step2:152-153` | `step2_summary.json`: 990 / 38 | Holds |
| 2.2 | "only the ambulance fleet **(step 4)** is synthesised" | `step2` docstring:10-11 | Step 4 synthesises nothing. The candidate base set is written by `step3_traveltime.py:284-286`; the fleet sizes are swept in `step5_optimize.py:300-301`. The named producer does not produce it — a wrong cross-reference, not an unfindable one; the actual producers are on the record. | **Wrong quantity** |
| 2.3 | "`amenity=clinic` is deliberately excluded" | `step2:40-41` | The Overpass query at `:42-50` requests `amenity=hospital` only ✓ | Holds |

#### Step 3 — travel time

| # | Claim | Where | Checked against | Verdict |
|---|---|---|---|---|
| 3.1 | "`travel_minutes = turnout + 5.75 × straight-line km`, … implied road speed of **14.6 km/h**" | `README:80-84` | `traveltime_params.json`: `minutes_per_straightline_km` 5.7539, `effective_speed_kmh` 14.5988 | Holds |
| 3.2 | "**VALIDATION**: model median 6.0 min vs observed 6.0 min" / "It **reproduces** the observed median response time of 6.0 minutes **exactly**" | `step3:266-267`; `README:82-83` | The median is quantile 0.50, which is **inside** the fitted window (`TRAVEL_DOMINATED_QUANTILE = 0.60`, `step3:96`, applied at `:115`). This is in-sample fit quality, not validation — the median is one of the 56 quantile points the least-squares fit minimised over. Stored value is 6.0389, not 6.0. | **Overstated** |
| 3.3 | "a long tail (p90 = 38 min) that distance cannot explain: time varies nearly twice as much as distance" | `README:86-89` | Recomputed from `build/response_times.csv` and the 2,270 crash-to-nearest-station distances: CV(time) = **1.446**, CV(distance) = **0.802**, ratio **1.80** | Holds |
| 3.4 | "2,270 georeferenced **fatal** crashes" | `step3` docstring:15; `README:59` | 2,270 rows of `Police Data_Delhi.xlsx` sheet `roaddetails` fall inside the Delhi bbox; the paired `accidentdetails` sheet types **2,291 of 2,296 as `Fatal`** and 2,275 carry ≥1 person killed | Holds |
| 3.5 | "the nearest-centroid method recovers **14.7 km/h** against a planted **25 km/h**" | `README:102-103` | `coverage-optimizer/kaggle/psap_coverage.py:219` plants `true_speed_kmh=25.0` ✓. The 14.7 result is recorded only in the source comment at `:514-515`; no build artifact stores it. | Holds |
| 3.6 | "measuring from each incident's *own* zone recovers **20.5 km/h**" | `README:103-104` | The string "20.5" occurs **nowhere in the repository** outside that one README line. The cited module records only the 14.7-vs-25 result. | **Untraceable** |
| 3.7 | "Schmid & Doerner (EJOR 2010) showed that using flat average travel times overstates coverage by **~24%** at peak" | `step3` docstring:8-9 | An external literature citation with no source in this repository. It is not a repo computation and could not be checked here — recorded rather than assumed correct. | **Not checkable in-repo** *(excluded from the tally — this is not a claim that failed)* |
| 3.8 | "The detour factor and average speed below are **CALIBRATED** against the 5,074 real dispatch→on-scene times" | `config.py:33-37` | `DEFAULT_DETOUR_FACTOR = 1.4` is an assumed constant — `step3:133-136` says the two are "not separately identifiable from this fit, so the detour factor is fixed at the standard urban value". `DEFAULT_SPEED_KMH = 22.0` is not the calibrated speed, which is 14.6. Neither value is calibrated. | **Wrong quantity** |

#### Step 4 — feasibility

| # | Claim | Where | Checked against | Verdict |
|---|---|---|---|---|
| 4.1 | Feasibility table: median `T_i` 17.2 / 2.8 min; 0 and 74 uncoverable zones; 0% and 42.8% of demand | `README:119-122` | `feasibility.json`: 17.2444 / 2.8112; 0 / 74; 0.0 / 42.7763 | Holds |
| 4.2 | "43% of Delhi's demand cannot meet the 30-minute chain wherever the fleet parks … a hospital-siting problem" | `README:124-127`; `step4:215-222` | Follows directly from the `T_i ≤ 0` definition at `step4:48-61` | Holds |
| 4.3 | "the 38-hospital scenario is a lower bound on real emergency capacity, and the 990 one is an upper bound" | `README:198-200` | Consistent with `step2:144-146` ("OSM tagging in Delhi is patchy") | Holds |

#### Step 5 — the optimizer

| # | Claim | Where | Checked against | Verdict |
|---|---|---|---|---|
| 5.1 | Fleet-sweep coverage table (20 → 60.8%, 30 → 78.2%, 50 → 94.6%, 70 → 98.8%, 100 → 99.9%) | `README:137-143` | `optimizer_results.json` `curve` and `build/step5_run.log`, both ✓ | Holds |
| 5.2 | "the ceiling is 57.2%" for emergency-capable hospitals | `README:147` | `feasible_ceiling` = 0.57224 | Holds |
| 5.3 | "Re-optimising the fleet **every 4 hours** gains only **+0.15 to +0.34** points at a fleet of 50" | `README:151` | The two ends are different computations. **+0.15** is step 5's six-block (four-hourly) headroom (`build/step5_run.log`). **+0.34** is step 6's **24-period hourly** headroom (`relocation_diagnosis.json` → `headroom_by_fleet`, fleet 50 = 0.34499, computed over `range(24)` at `step6:153-158`). The range presents an hourly figure as a four-hourly one. | **Wrong quantity** |
| 5.4 | "**142 relocations a day** buy almost nothing over zero" | `README:152`; `step6` docstring:5 | `build/step5_run.log`: β=0.0000 → 93.81% with 142 moves; β≥0.005 → 93.59% with 0 moves ✓. Note it is **absent from `optimizer_results.json`**, whose frontier begins at β=0.005 and whose largest move count anywhere is 2. | Holds |
| 5.5 | `build/optimizer_results.json` is step 5's output | implied throughout | **No current code path produces this file.** `step5_optimize.py:496-503` writes `periods`, `busy_fraction_by_period`, `call_rate_by_period`, `coverage_periodic_ideal`. The stored file has none of them; it has `busy_fraction` (a scalar) and `coverage_hourly_ideal`. Its `solver` is `HiGHS`; the committed run log says CBC. Its `headroom_points` is **0.5398**; the log's is **0.15**. Its frontier has 3 points; the code sweeps 5 and the log shows all 5 solving. It is the output of a superseded version of step 5 that ran 24 hourly periods at a constant `q`. | **Untraceable** |
| 5.6 | "Delhi's call volume swings 5.25x between 04:00 and 21:00" | `step5:407` | Reproduced exactly from `build/demand_hourly.csv` (see §8.2). Note the six-block aggregation applied two lines later flattens it to 3.0× in the model that consumes it. | Holds |
| 5.7 | "Solved with PuLP + **HiGHS** (falls back to CBC)" | `README:185` | Backwards, and contradicts `README:19` ("Steps 5 and 6 default to the CBC solver") on the same page. The code default is CBC with HiGHS as the fallback (`step5:79-83`, `:297-299`). | **Wrong quantity** |
| 5.8 | Marginal-value arithmetic: "with q=0.3 the 6th ambulance contributes (1−q)q⁵ = 0.0017"; "with q around 0.1 the 5th adds (1−q)q⁴ = 0.0001"; "174 bases × 24 periods × 8 neighbours is ~33k integer flow variables" | `step5:53-56`, `:165-172` | 0.7 × 0.3⁵ = 0.0017 ✓; 0.9 × 0.1⁴ = 0.00009 ✓; 174 × 24 × 8 = 33,408 ✓ | Holds |
| 5.9 | "A fixed fleet of 150 … at 7.65 calls/hour the busy fraction is 0.04, every zone is trivially covered, and there is nothing left to optimise" | `step5:326-331` | 7.645 × 0.75 / 150 = 0.038 ✓ (this claim matters again in row 9.1) | Holds |

#### Step 6 — why relocation gains so little

| # | Claim | Where | Checked against | Verdict |
|---|---|---|---|---|
| 6.1 | "mean hour-to-hour spatial correlation is only 0.68"; "top-20 zones shared between consecutive hours 51%" | `README:155-156`; `step6:83-89` | `relocation_diagnosis.json`: 0.68186 / 0.51458 | Holds |
| 6.2 | "just **2** of the top-20 busiest zones stay in the top 20 all day" | `README:156-157` | Exists only in the orphan `spatial_stability.json` (`zones_always_in_top20: 2`). `step6:87` builds the 24 top-20 sets but never intersects them. | **Untraceable** *(known #4)* |
| 6.3 | "a single ambulance in range already covers a zone with probability 0.885; the second adds only 0.10"; "the third 0.01" | `README:158-159`; `step6` docstring:15-16 | q = 0.11468: 1−q = 0.885 ✓, (1−q)q = 0.1015 ✓, (1−q)q² = 0.0116 ✓ | Holds |
| 6.4 | "The median zone is reachable from ~7 bases" | `README:160`; `step6` docstring:16 | Recomputed from `tt_base_to_zone.npy` and `time_budget_Ti.npy`: median **7**, mean 7.7 | Holds |
| 6.5 | "headroom peaks at a fleet of 30 (+1.10 points) and falls to +0.11 by a fleet of 70" | `README:164-165` | `headroom_by_fleet`: 1.0977 at 30, 0.11229 at 70 | Holds |
| 6.6 | "the optimizer beats a **random sensible** allocation by 26 percentage points" | `README:167-168`; `step6` docstring:18-19 | The baseline draws uniformly from `used_bases` (`step6:114-125`) — bases covering ≥1 zone, which is **all 174 of them**, verified. It is uniform-random placement with **no demand information at all**. "Sensible" implies a competent naive baseline; a demand-proportional placement was never measured, so 26 points is an upper bound on the optimizer's advantage, not a measurement of it. (`PROJECT_STATUS.md` says only "over random" and is correct — row P3.) | **Overstated** |
| 6.7 | "Relocation only pays under scarcity. Once the fleet is large enough that coverage saturates, fleet size and hospital access dominate vehicle placement." | `README:171-172`; `step6:169-171` | Supported by the full `headroom_by_fleet` curve | Holds |

#### Step 7 — the optimizer versus the real deployment

| # | Claim | Where | Checked against | Verdict |
|---|---|---|---|---|
| 7.1 | "Delhi already deploys 817 units across 165 stations" | `step7` docstring:9 | `calibration.json`: `fleet.n_units` 817, `n_bases` 165 ✓. `real_fleet_results.json` records 814 across 164 after the name join, and `step7:125-126` prints the shortfall. | Holds |
| 7.2 | "**Nothing here is synthesised.**" | `step7` docstring:13 | The coverage matrix is built from `tt_base_to_zone.npy` — the step-3 straight-line model with the **assumed** detour factor 1.4, over the **synthesised** base set. Each unit's base is *inferred* as its modal station. `SERVICE_MIN = 30` is an assumption the same docstring declares 26 lines later (`:36-39`, "this is an assumption and it is stated"). The file contradicts itself. | **Overstated** |
| 7.3 | "busy fraction q = 0.1138 **(the optimizer previously ASSUMED 0.115)**" | `step7:129-132` | 0.115 was **computed**, not assumed (`step5:94-102`), and from unrelated inputs: 50 synthetic ambulances, 66,974 calls in 2018, 45-minute service. Step 7's 0.1138 uses 814 police vans, 137,791 calls in Jan 2019, 30-minute service. The near-agreement is coincidental and the parenthetical invites it to be read as corroboration. | **Overstated** |
| 7.4 | "one unit does 28× the work of another" | `step7:151-152`; `step8` docstring:7-8 | `real_fleet_results.json`: `imbalance_ratio` 28.3; busiest BINDA PUR 559.5 calls/unit, idlest TUGLAK ROAD 19.8 | Holds |
| 7.5 | "Getting the **STATIC** plan right is where the value is — and this measures exactly that, against a real deployment" | `step7:190-194` | What step 7 measured is a **maximum gain of +0.09 points** (radius 6.0, 265 units moved), falling to **0.00** by radius 12 — *smaller* than the +0.3 the same paragraph dismisses as "almost nothing". The ~26-point story is carried over from step 6's synthetic-baseline comparison and attached to a result that does not show it. | **Overstated** |

#### Step 8 — the fleet as queues

| # | Claim | Where | Checked against | Verdict |
|---|---|---|---|---|
| 8.1 | The Erlang-C wait (0.2 min) is validated against an observed 6.2 min, `relative_error: 0.968`, blamed on the 30-minute service time or the station-bound assumption | `step8:151-158`; `queueing_results.json` `validation` | The 6.2 is `calibration.json` → `queueing.mean_min`, the **call-received → unit-dispatched** delay. `training-kit/calibrate.py:261-307` already established it is human call processing, not queueing: `corr_volume_vs_delay` = **+0.0253**. Neither named cause is the cause. | **Wrong quantity** *(known #1)* |
| 8.2 | "Mean wait falls 0.20 → 0.00 min (**100% reduction**), at zero cost" | `step8:200-202`; `optimised.mean_wait_min` = 0.0 | A 100% reduction of a 0.2-minute wait, achieved by moving 132 of 817 units | **Overstated** *(known #2)* |
| 8.3 | "calls wait a median of 4 minutes" | `step8` docstring:8 | 3.97 min is the same call-received → dispatched human gap as 8.1, not a wait for a vehicle | **Wrong quantity** |
| 8.4 | "The model is **validated** the only way that means anything — against the 109,945 real observed waits." | `step8` docstring:22-23 | The stored `relative_error` is **0.968**, and the code's own branch at `:156-158` prints the failure message ("Off by 97%"). The docstring asserts a validation the run did not produce. | **Overstated** |
| 8.5 | "**74% of real dispatches are same-station**: units are bound to their beat" | `step8` docstring:12-13 | `calibration.json` → `travel.same_station_fraction` = 0.74 ✓ — but computed over `n_rows_available` = **2,848 rows**, the ones carrying an arrival time. That is **2.1% of the 137,791-row log**, the same 2.1%-filled column §4.3 of this document flagged. True of the subsample, stated as a property of dispatches in general — and it is the sole justification for replacing the pooled model with 165 station queues. | **Overstated** |
| 8.6 | "THE FLEET AS **165** QUEUES" / "165 stations · 817 units" | `step8:137-141`; `queueing_results.json` | `n_stations` 165, `fleet` 817 ✓. Note the "165" in the banner at `:138` is hard-coded rather than derived from `len(stations)`, so it will not follow the data if the data changes. | Holds |
| 8.7 | "0 stations overloaded, max utilisation 37.6%" | `step8:161-174`; `current` block | `queueing_results.json`: `overloaded_stations` 0, `max_utilisation` 0.376 | Holds |

#### Cross-cutting — build integrity

| # | Claim | Where | Checked against | Verdict |
|---|---|---|---|---|
| 9.1 | `build/alloc_static.npy` and `build/spatial_stability.json` are optimizer outputs | implied | **Neither has a producer anywhere in the repository.** `call-agent/frontend/fleet_dispatcher.py:45-51` lists `alloc_static.npy` as `_REQUIRED` and `:200` loads it at startup, so a clean checkout that runs all eight steps yields a build the demo raises `FileNotFoundError` against. **New detail:** `alloc_static.npy` allocates **150 units across 61 bases** — that is `config.FLEET_SIZE = 150`, a size that appears **nowhere** in step 5's grid, and precisely the fixed-fleet configuration `step5:326-331` documents as degenerate. The live demo's fleet plan is the output of the configuration the optimizer argues against. | **Untraceable** *(known #3, amplified)* |
| 9.2 | "The complete optimizer pipeline **with all build artifacts**" | `PROJECT_STATUS.md:163` | Two artifacts in `build/` have no producer and one results file (row 5.5) cannot be regenerated by the code that claims to write it. The pipeline does not reproduce its own build. | **Overstated** |
| 9.3 | "Delhi's CATS ambulance fleet is roughly this size" (`FLEET_SIZE = 150`) | `config.py:43-45` | No source anywhere in the repository. It is load-bearing — it is the fleet size baked into `alloc_static.npy`, which the live demo dispatches from. | **Untraceable** *(a real figure now exists — see note below)* |
| 9.4 | "Reachability never reaches Agent 2 — `zone_hospital_time.csv` has `time_budget_Ti_min`; nothing consumes it" | §6 of this document, :403 | `call-agent/frontend/fleet_dispatcher.py:45-51` requires and loads **both** `zone_hospital_time.csv` (`:199`) and `time_budget_Ti.npy` (`:202`). §7 item 3 of this same document records that handoff as built on 28 July. The row is stale and contradicts its own document. | **Wrong quantity** |
| 9.5 | `build/real_fleet_results.json` (written 2026-07-12 02:21) and `build/queueing_results.json` (written 2026-07-12 02:23) are current outputs reflecting today's `build/` inputs | implied — rows 7.1, 7.4, 7.5, 8.6 and 8.7 read their values from these two files | `zones.csv`, `bases.csv` and `tt_base_to_zone.npy` — the inputs step 7 reads — were all regenerated 2026-07-26 21:23, more than two weeks after both result files were written. Neither file records which inputs produced it, so nothing in the repo confirms the stored values reflect the current `build/` rather than the pre-regeneration one. | **Untraceable** |

---

### 8.4 What this audit adds to the repair list

Already covered by the plan: rows 6.2 and 9.1 (Task 4), 8.1 / 8.2 / 8.3 / 8.4 / 8.5
(Task 5), 5.5 (Tasks 6 and 7 re-run steps 5–8), and the README rows 1.4, 3.6, 5.3, 5.7,
6.6 (Task 8's README repairs).

**Not yet covered by any task, and needing to be added:**

1. `PROJECT_STATUS.md:119` — P1, the "70 ambulances reach the 95% target" claim.
2. `PROJECT_STATUS.md:125-126` — P4, "a proven lower bound".
3. `PROJECT_STATUS.md:163` — row 9.2, "with all build artifacts".
4. `step1_build_demand.py:193-197` — row 1.2, the relocation conclusion in the print.
5. `step2_fetch_hospitals.py:10-11` — row 2.2, the wrong step cross-reference.
6. `step3_traveltime.py:266-267` — row 3.2, "VALIDATION" on an in-sample point.
7. `step3_traveltime.py:8-9` — row 3.7, the unverifiable Schmid & Doerner figure.
8. `config.py:32-37` and `:43-45` — rows 3.8 and 9.3.
9. `step6_why_relocation_fails.py:18-19` — row 6.6, the docstring half of "random sensible".
10. `step7_real_fleet.py:13`, `:129-132`, `:190-194` — rows 7.2, 7.3, 7.5.
11. §6 of this document, line 403 — row 9.4.

**Ten of the eleven were added to the plan and are now done. The eleventh, row 3.7, is
recorded in §8.7 as deliberately left, with its reason.** §8.7 records the outcome of every
failing row, including two that this list missed.

---

### 8.5 Recorded and deliberately left alone

These are accuracy or disclosure observations, not correctness faults. They are written
down so they are not rediscovered, and no change is proposed here.

- **The fitted turnout time is zero.** `traveltime_params.json` → `turnout_min` =
  6.6 × 10⁻²², i.e. the model has no mobilisation time at all. It is the lower bound of the
  `[0, 5]` box the fit was constrained to (`step3:118-124`), so the fit wanted a negative
  turnout and was stopped at zero. The README writes the model as "turnout + 5.75 × km",
  which reads as though the turnout term carries weight. It carries none.
- **The 10-minute on-scene assumption is not in the README.** `ON_SCENE_MIN = 10.0`
  (`config.py:28`) drives the headline 42.8% as directly as the 30-minute budget does. It
  is stated in `config.py` and in `calibration.json` → `assumptions`, but `README:35` writes
  the `T_i` formula with "on-scene care" as a symbol and never gives its value.
- **`README.md` documents six of the eight steps.** Steps 7 and 8 are absent from the run
  list at `:11-17` and from "Models implemented" at `:174-186`, which lists three models
  and omits the Erlang-C one. (Task 8 already plans to document steps 7–8.)
- **Step 5's block aggregation slightly overstates quiet-block volume.**
  `step5:414-417` uses `groupby("zone_id")["rate_per_hour"].mean()`, which averages over
  only the hours a zone has a row for. Zones with no calls in an hour have no row, so the
  mean is taken over fewer hours and comes out high. It is why the log reports a 3.7
  calls/hour minimum where the data gives 3.575. `step6:70-75` does the same aggregation
  correctly, with `fillna(0.0)`.
- **Step 7's near-100% coverage is structural.** Zones and bases are the same 174 points,
  so a unit at station *j* reaches zone *j* in zero minutes and every staffed station
  covers itself. That is why `coverage_actual` is 0.9991 at a 6-minute radius. Step 8's
  docstring already recognises this as the contradiction it exists to resolve.
- **No step calls `provenance.attach`.** Every file in `build/` is therefore `UNSTAMPED`
  and `check_build.py` cannot exit 0 until the steps are wired up. This is what the rest of
  the plan does.

*Update, 2 August.* Five of these six were picked up anyway, because the documentation pass
had to touch the same paragraphs: the zero turnout, the 10-minute on-scene assumption and
step 7's structural coverage are now stated in `coverage-optimizer/README.md`, that README
documents all eight steps rather than six, and every step calls `provenance.attach` as of
commit `2467097`. **Only one is still open as recorded:** step 5's block aggregation
averaging over present hours instead of all 24 (`step5:414-417`). That one is an accuracy
change, not a claim, and is deliberately still untouched.

---

### 8.6 What this audit does not establish

> This audit establishes that every claim examined either holds or has been corrected. It
> does not establish that no further problems exist.

Two limits were worth stating plainly beside it when this section was written on 1 August,
and both have since been closed out rather than left hanging.

The first: the corrections themselves were made by the tasks that followed — this section
recorded what had to change, it did not change it. **§8.7 now records what happened to each
one.**

The second: the audit read code and stored artifacts; it did not re-run a single step.
Where a claim was checked against a value in `build/`, what was verified is that the
sentence matches the stored number — not that the stored number is what today's code would
produce. Row 5.5 is exactly that failure, found by comparing key names rather than by
re-running, and it is the reason a provenance stamp is worth having. **All eight steps were
re-run on 2 August** (`results/optimizer_rerun_2026-08-02.md`): no published figure moved,
and the one figure that did move was row 5.5's, exactly as predicted.

What is still not established is unchanged: that no further problems exist. This audit
examined 56 claims. It did not examine the models themselves, and a sentence that matches
its artifact can still describe a computation that is the wrong one to be doing.

---

### 8.7 Outcomes — every failing claim, and where it ended up

*Written 2 August 2026, after the repairs. §8.4 recorded what had to change; this records
what happened to each of it, so that no row is left carrying a verdict and no outcome.*

All 26 failing claims are closed, and merged to `main` on 2 August. **Two of them —
rows 8.3 and 8.5 — were found still open while writing this section**, because Task 5's
brief had scoped only part of the docstring that carries them; they are fixed in the
documentation commit below. One further claim, from §8.2, sits outside the optimizer and is
recorded as **open** with the correct figure beside it.

"the documentation commit" below means the 2 August commit *"Bring the optimizer's
documentation back in line with what it computes"*, which is the last of this pass.

#### The four published claims

| # | Verdict | Outcome |
|---|---|---|
| P1 | Overstated | **Fixed** — the documentation commit. `PROJECT_STATUS.md` now says 70 is the smallest fleet size *tested*, gives the grid, and states that the true minimum in (50, 70] was never searched; the dropped expected-coverage caveat is restored. `README.md` carries the same correction. The grid itself is unchanged — that would be an accuracy change. |
| P4 | Overstated | **Fixed** — the documentation commit. "Proven lower bound" is downgraded to a direction that is argued rather than measured, and the 20.5 km/h that carried half the argument is withdrawn (row 3.6). |
| P2, P3 | Holds | No change needed. Both re-confirmed by the 2 August re-run. |

#### The step-by-step rows

| # | Verdict | Outcome |
|---|---|---|
| 1.2 | Overstated | **Fixed** — `b3990fc`. `step1_build_demand.py`'s peak/quiet print no longer concludes that hourly relocation is worth doing; it quotes the measured +0.15 / +0.34 instead. |
| 1.4 | Wrong quantity | **Fixed** — the documentation commit. The heading now reads "Why **52%** of the dispatch log is dropped", with the 47.95%-kept / 52.05%-dropped arithmetic written out beneath it. |
| 2.2 | Wrong quantity | **Fixed** — `b3990fc`. `step2_fetch_hospitals.py` now credits step 3 (candidate bases) and step 5 (fleet sizes) instead of step 4, which synthesises nothing. |
| 3.2 | Overstated | **Fixed in two halves** — the print in `b3990fc` (VALIDATION → IN-SAMPLE FIT), the matching README sentence in the documentation commit ("reproduces … exactly" → in-sample fit, with the model's own 6.04 median given). |
| 3.6 | Untraceable | **Fixed by withdrawal** — the documentation commit. No producer exists for the 20.5 km/h, so none could be cited. The figure is removed from `README.md` and recorded there as unreproducible; the 14.7-against-25 figure beside it is kept, with a note that it lives only in a source comment and no artifact stores it. |
| 3.8 | Wrong quantity | **Fixed** — `b3990fc`. `config.py`'s comment states that neither the detour factor nor the speed is calibrated. Added to the README's known limitations in the documentation commit. |
| 3.7 | *Not checkable in-repo* | **Deliberately left.** An external literature citation with no in-repo artifact; it is not one of the 26 and no repair text was ever specified for it. Recorded rather than assumed correct, as originally written. |
| 5.3 | Wrong quantity | **Fixed** — the documentation commit. The +0.15 (four-hourly, step 5) and +0.34 (hourly, step 6) are now two rows of a table with their source files named, not one range presented as four-hourly. |
| 5.5 | Untraceable | **Fixed** — `2467097` (every step stamps its inputs) and `b76b923` (all eight steps re-run). `optimizer_results.json` was regenerated by the current code; `relocation.headroom_points` moved **0.5398 → 0.1525**, confirming the stored file had been a fossil of a superseded version. The figure was never published. `check_build.py` now reports the file `CURRENT`. |
| 5.7 | Wrong quantity | **Fixed** — the documentation commit. "Models implemented" now says PuLP + **CBC** by default with `--solver highs` as the alternative, matching both `README.md`'s own solver paragraph and `step5_optimize.py:67-90`. |
| 6.2 | Untraceable | **Fixed** — `b3f2f02`. `step6_why_relocation_fails.py` computes `zones_always_in_top20` into `relocation_diagnosis.json`; the orphan `spatial_stability.json` is deleted. The re-run produced **2**, matching the orphan file it replaced — the claim was true, it simply had no producer. |
| 6.6 | Overstated | **Fixed in three places** — `b3990fc` (docstring), `1aaabaa` (print and comment) and the documentation commit (`README.md`). "Random *sensible*" is now "uniform-random over all 174 bases, with no demand information", and the 26 points is stated as an upper bound on the optimizer's advantage. |
| 7.2 | Overstated | **Fixed** — `b3990fc`. `step7_real_fleet.py`'s docstring names what is real (fleet, demand) and what is not (travel-time matrix, candidate bases, `SERVICE_MIN`) instead of claiming "Nothing here is synthesised". |
| 7.3 | Overstated | **Fixed** — `b3990fc`. The print says step 5 **computed** 0.115, from different inputs, rather than "ASSUMED" — so the near-agreement is not read as corroboration. |
| 7.5 | Overstated | **Fixed** — `b3990fc`. The verdict states the measured **+0.09-point** static gain and says plainly that step 6's ~26-point gap does not show up against a real deployment. |
| 8.1 | Wrong quantity | **Fixed** — `6566a5b`. The false validation is gone from the code, the printed output and the saved results; `queueing_results.json` now carries `validation.comparable: false` and the reason, in place of `relative_error`. |
| 8.2 | Overstated | **Fixed** — `6566a5b`. The "100% reduction" headline is replaced by the imbalance framing, which does not depend on the queue model. |
| 8.3 | Wrong quantity | **Fixed — and it was still open until now.** The documentation commit removes "calls wait a median of 4 minutes" from `step8_queueing.py`'s docstring, where it was cited as evidence of queueing. Task 5's brief scoped only docstring lines 20-25, so this row had a verdict and no outcome; found by this section's own walk of the table. |
| 8.4 | Overstated | **Fixed in two halves** — `6566a5b` replaced the docstring body, but the module's one-line summary still read "and validate against real waits", contradicting the body six lines below it. The documentation commit fixes the summary. |
| 8.5 | Overstated | **Fixed — and it was still open until now**, for the same reason as 8.3. The documentation commit states the 74% as a property of the **2,848 rows** carrying an arrival time (2.1% of the log) rather than of Delhi dispatches in general, in both `step8_queueing.py` and `README.md`. |
| 9.1 | Untraceable | **Fixed** — `b3f2f02`, `d73a486`, `01482b7`. Step 5 writes `alloc_static.npy`; step 6 replaced `spatial_stability.json`. The 150 across 61 that `config.FLEET_SIZE` had baked in traced to code that no longer exists — 150 is not among the ten fleet sizes step 5 tests. Restoring the producer (`b3f2f02`) initially pointed the demo at step 5's deliberately constrained relocation fleet instead: **50 units across 45 bases**, reproducible but incidental, since that fleet is chosen only to leave scarcity for relocation to relieve and is meaningless as a deployment. `d73a486` and `01482b7` corrected this: `alloc_static.npy` now holds **70 units across 49 bases**, solved separately, at its own recomputed busy fraction, at the fleet size this project publishes as reaching the 95% / 30-minute target (`step5_optimize.py:393-406`). The relocation analysis keeps its constrained 50 (`step5_optimize.py:408-417`); the two answer different questions and no longer share an answer. |
| 9.2 | Overstated | **Fixed** — the documentation commit. `PROJECT_STATUS.md` states what is true after this branch's work, with the superseded wording and the reason quoted beside it. |
| 9.3 | Untraceable | **Fixed by disclosure, not by sourcing** — `b3990fc`. No source for `FLEET_SIZE = 150` exists anywhere, so none could be cited; `config.py` now says exactly that, and the README's limitations repeat it. |
| 9.4 | Wrong quantity | **Fixed** — `b3990fc`. The stale §6 row is struck through and corrected to record the 28 July handoff that its own document already described. |
| 9.5 | Untraceable | **Fixed** — `2467097` and `b76b923`. Both files now carry provenance stamps, and the re-run showed steps 7 and 8 reproduce their two-week-old values exactly: same 814 units across 164 bases, 137,791 calls, q = 0.1138, 28.3× imbalance, 0.2-minute predicted wait. The exposure was real and the damage was zero — which was not knowable before the re-run. |

#### The one row left open

| Where | Verdict | Outcome |
|---|---|---|
| §8.2 — `training-kit/calibrate.py:265-267`, "the 10.9x swing between 04:00 and 22:00" | Wrong quantity | **OPEN. Not fixed.** This is in `training-kit/`, outside the optimizer, and no task in this correctness pass covers that file; §8.4's repair list does not name it either. It is recorded here with the answer so the fix is a one-line edit for whoever takes it: against the file that script itself writes, max/min over `by_hour_calls` is **10.80** (9,102 calls at 22:00 against 843 at 05:00), and 04:00-vs-22:00 read literally is **10.75**. `PROJECT_STATUS.md`'s published 10.8 is the correct figure; only the comment that appears to source it is wrong, so nothing published is affected. |
