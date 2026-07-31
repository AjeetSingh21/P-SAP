# PSAP — Measured findings, 27–28 July 2026

Every number below was measured on this machine and names the file it came from.
Scripts are in `scripts/`, raw outputs in `logs/`, result files in `results/`.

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
| Reachability never reaches Agent 2 | `zone_hospital_time.csv` has `time_budget_Ti_min`; nothing consumes it |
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

**What genuinely remains**, beyond 1 and 2 above: the 167 no-injury Bengaluru records have
never been run. Every measurement here tests whether the system recognises an emergency;
none tests whether it declines to call a non-emergency one.
