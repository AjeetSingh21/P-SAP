# PSAP — Project Status Report

*Updated 2026-08-03. Every number below is measured and its source file is named.*

> ## ⚠ Where this stands right now — 9 August 2026, read this first
>
> **Resolved and landed. The headline number got worse, and that is the finding.**
> The stand-down work is complete through Task 4. `e966bde` inverted the injury rule, and a
> replay of the gate over the recorded 158 shows the measured stand-down falling from
> **48/158 (31%) to 17/157 (11%)**. Nothing regressed. The 30% was withholding ambulances on
> a signal that was never earned, and removing it is the point.
>
> | Task | State |
> |---|---|
> | 1. Kannada word boundaries + cue-reachability gate | **committed** `78495f6` |
> | 2. Tri-state `_injured` (True / False / **None**) | **committed** `17a0ebe` |
> | 3. The dispatch gate, both files | **committed** `e966bde` — *was BLOCKED, now resolved* |
> | 4. Derive Kannada injury cues from labelled FIRs | **committed** `f474eaa` — **cues NOT adoptable, see below** |
> | 5. Adopt cues, re-measure, document | **closed as "do not adopt"** — the spec's stated fallback |
>
> ### What Task 3 was blocked on, and how it was resolved
>
> The gate was right; the signal under it was not. `_injured` returned a confident `False`
> for `"someone is trapped and dying"` — *we read the text and nobody is hurt*, about a man
> who is dying — because **trapped, dying, dead, crushed, drowning, choking, buried** and
> **"not moving"** were not in `_INJURY_CUES`. Harmless until the gate began reading that
> value; the gate change converted every gap in the vocabulary into a withheld ambulance.
> `stress_test.py` caught it at 27/28.
>
> **The missing words were not added.** That would have turned the test green and left the
> class of defect intact — the next missing word is the next withheld ambulance, found when
> it happens. No cue table in any language is complete, so *"no cue matched"* can never be
> evidence of safety. Instead the rule was inverted:
>
> | `_injured` | means | withholds? |
> |---|---|---|
> | `True` | an injury cue fired | no |
> | `False` | an injury cue fired **and was negated** — "nobody is hurt", "koi ghayal nahi" | **yes, only here** |
> | `None` | silence, or a script with no vocabulary | no |
>
> **Withholding now requires that somebody said so.** Absence of evidence that anyone is
> hurt is no longer treated as evidence that nobody is.
> `cue_reachability_test.py` check 4 pins this with seven English descriptions of a person
> in mortal danger the table has no word for, and asserts the converse, so the narrowing
> cannot silently disable stand-down altogether.
>
> ### Why the number went down, which is the honest result
>
> Replayed by [`docs/analysis-2026-07/scripts/standdown_gate_replay.py`](docs/analysis-2026-07/scripts/standdown_gate_replay.py)
> — the recorded model output held fixed, only `_injured` and the gate recomputed, seconds
> instead of four hours:
>
> ```
> ambulance withheld, as recorded :  48/157  (31%)
> ambulance withheld, replayed    :  17/157  (11%)
> _injured over all 157           :  None (cannot tell)  ×157
> ```
>
> All 157 return `None`: `_INJURY_CUES` has no Kannada, so the system cannot claim nobody is
> hurt, and the ambulance goes. **Every stand-down that disappeared was a stand-down on a
> `False` that only ever meant "no cue matched".** *(This is a projection, not an end-to-end
> measurement — the model is not re-run. The four-hour `bengaluru_standdown_test.py` is still
> the number of record, and until it is repeated the last end-to-end figure remains 48/158.)*
>
> ### Task 4 measured 100% recall, and the number is invalid
>
> The derivation ran clean, untuned, and reported **37/37 (100%)** held-out recall — over
> the ≥80% bar Task 5 was gated on. It was not adopted, because the recall is
> self-consistent rather than valid: **the FIR PDFs have a broken ToUnicode cmap.** Every
> combining vowel sign and virama extracts as a base consonant (U+0CCD and U+0CBE both
> arrive as ರ), so `ಕರ್ನಾಟಕ` comes out `ಕರರರಟಕ`. Across an 80-file sample: 6 vowel marks
> total against ~100k letters, and the well-formed spellings of *accident, injury, hospital,
> collision* — including `ಗಾಯ`, the exact word being hunted — appear in **0 of 80**. The
> cues were matched against more output from the same broken extractor. Real caller
> transcripts are well-formed Unicode, in which not one of those 40 strings can occur.
>
> Note that `cue_reachability_test.py` check 1 **cannot** catch this: it feeds each cue back
> through `_injured`, so a mangled cue matches itself and passes.
>
> Under the *old* semantics adopting them would have been catastrophic — `kannada` enters
> `_CUE_SCRIPTS`, `None` stops being returned, and every Kannada call reports a confident
> `False`. Verified directly that the Task 3 inversion removes that failure mode: with
> `kannada` forced into `_CUE_SCRIPTS` and no cue able to match, `_injured` returns `None`,
> not `False`. The design change is load-bearing beyond the test that motivated it.
>
> **So Kannada remains unreadable and the stand-down number stays unearned until the text
> layer is fixed** (a different extractor, OCR, or the source's legacy-font mapping). That is
> the next piece of work and it is not in this plan.
>
> ### The zone list is complete for its source, and its source is not complete for Delhi
>
> *Added 9 August 2026, and it corrects a claim made earlier the same day.*
>
> `zones.csv` holds **174** zones. That is **correct**: `PSLL.xlsx` lists 175 police
> stations, all 175 fall inside the Delhi bounding box, and two of them are the same
> station spelled differently (`K.N. KATJU MARG` / `K.N.KATJU MARG`), correctly merged.
> Nothing is dropped in error.
>
> *An earlier note in this session said `zones.csv` was "missing stations that exist in
> Delhi (LAXMI NAGAR, MOHAN GARDEN, SHASTRI PARK)". **SHASTRI PARK was wrong** — it is
> present as `SHASTRI PARK METRO STATION`. That list was read off the `ps_name` column of
> `2018.xlsx`, which is contaminated with incident addresses ("ITO RED LIGHT", "VASANT
> VIHAR FLYOVER KE NICHE"), and was not checked against the source file.*
>
> What is real: **LAXMI NAGAR, MOHAN GARDEN and KALINDI KUNJ** are Delhi police stations
> absent from `PSLL.xlsx`. The project therefore has **no coordinates for them anywhere**,
> and an address in those areas cannot resolve to a zone. This is a gap in the source data,
> not a defect in the build.
>
> **Deriving the coordinates from CATS was tried and refused.**
> `datasets/ambulance-2018.xlsx` carries LAT/LONG on every dispatch, so taking the median of
> rows whose address names each area looked like the method that produced the locality
> gazetteer. A positive control killed it —
> [`docs/analysis-2026-07/scripts/derive_station_coords_control.py`](docs/analysis-2026-07/scripts/derive_station_coords_control.py):
>
> ```
> derived vs KNOWN station coordinates, 10 controls
>   median error  4.7 km        worst (NARELA, 5,036 rows)  23.6 km
>   p90 spread of the rows themselves: 16-24 km on every station
> ```
>
> More rows made it worse, not better: `Patient Address` and `LAT`/`LONG` do not describe the
> same place. At the fitted 5.754 min per straight-line km, a 4.7 km siting error fabricates
> **~27 minutes** of ETA, and a demand zone is also an ambulance BASE here, so every travel
> time computed from it would be wrong in both directions.
>
> Adding zones also reshapes every build artefact — `tt_base_to_zone` (174×174),
> `tt_zone_to_hospital` (174×990), `alloc_static`, `time_budget_Ti` — so steps 1–5 must be
> re-run and every published coverage number changes. Worth doing with **real** coordinates
> from an authoritative source; not worth doing with guessed ones, which would be
> undetectable and permanent.
>
> ### Still open, unrelated to the gate
>
> **11% of the 158 records report ≥10 victims** — up to 53 — for single-vehicle checkpoint
> stops, and those alone account for 72 of the 181 ambulances. An extraction defect,
> independent of the gate, deliberately out of scope, not yet measured. It now matters *more*:
> with `_injured` returning `None` on Kannada, `hurt` falls back to `victims > 0`, so an
> invented victim count is what dispatches.
>
> ---
>
> <details>
> <summary><em>Superseded — the 8 August failure report, kept because the numbers below are
> still the last end-to-end measurement</em></summary>
>
> **The most important measurement in this project was made on 8 August, and the system
> failed it.** The stand-down test — the only test that asks whether the system knows when
> *not* to dispatch — ran to completion on 158 Bengaluru FIRs in which nobody was hurt.
>
> | | |
> |---|---|
> | Ambulance correctly withheld | **48/158 (30%)** |
> | False positives | **110** crews rolled to a drunk-driving checkpoint |
> | `injured` flag correctly not set | 158/158 (100%) |
>
> **The model was not what failed.** Extraction got the safety-critical field right every
> time. The dispatch gate ignored it, because `"ambulance" in services` is derived from
> incident *type* and short-circuited the injury check before it was ever read. The injury
> gate could only ever withhold from a `crime`. Evidence:
> [`docs/analysis-2026-07/results/bengaluru_standdown_results.csv`](docs/analysis-2026-07/results/bengaluru_standdown_results.csv),
> 158 rows, locations reduced to a length.
>
> ### A fix is half-landed. Do not assume the tree is finished.
>
> Design: [`docs/design/specs/2026-08-08-injury-gate-standdown-design.md`](docs/design/specs/2026-08-08-injury-gate-standdown-design.md)
> Plan: [`docs/design/plans/2026-08-08-injury-gate-standdown.md`](docs/design/plans/2026-08-08-injury-gate-standdown.md)
>
> | Task | State |
> |---|---|
> | 1. Kannada word boundaries + cue-reachability gate | **committed** `78495f6` |
> | 2. Tri-state `_injured` (True / False / **None**) | **committed** `17a0ebe` |
> | 3. The dispatch gate, both files | **BLOCKED — suite fails, must NOT be committed** |
> | 4. Derive Kannada injury cues from labelled FIRs | not started |
> | 5. Adopt cues, re-measure stand-down, document | not started |
>
> ### ⛔ Task 3 fails the suite and must not be committed. It is uncommitted in the working tree.
>
> ```
> M  call-agent/console/session.py                  gate changed
> M  call-agent/frontend/streamlit_app.py           mirrored gate changed
> M  call-agent/run_tests.py                        GATES = 11, docstring counts corrected
> ?? call-agent/mtp2_eval/standdown_gate_test.py    new gate, 10/10 passing
> ```
>
> The eleven-gate suite was run against it on 9 August: **10 of 11 pass, `stress_test.py`
> FAILS.** The failing case is the one that matters most:
>
> ```
> FAIL   Model says LOW, caller says someone is trapped and dying
>        -> fire/critical  hurt=False  [fire=1]
>        !! NO AMBULANCE — a hurt person got no medical help
> ```
>
> `pipeline_test` passed 8/8 including both regression guards, and the new gate test passes
> 10/10 with both mirrored gates agreeing. The architecture is right. The signal underneath
> it is not.
>
> ### Why it fails, and why this is bigger than one test case
>
> `_INJURY_CUES` has no English entry for **trapped, dying, dead, died, crushed, drowning,
> choking, buried,** or **"not moving"**. Verified directly:
>
> ```
> _injured("someone is trapped and dying")  ->  False
> _injured("a man is trapped inside")       ->  False
> ```
>
> That is a confident `False` — *we read the text and nobody is hurt* — about a person who is
> dying. Before the gate change it was harmless, because `type=fire` dispatched an ambulance
> regardless. **The gate change converts every gap in the cue vocabulary into a withheld
> ambulance.**
>
> The tri-state fixed the wrong half of the problem. It distinguishes *"this script has no
> vocabulary"* (`None`) from *"we read it"* (`False`) — but within a script it treats
> **cue absence as injury absence**, and that is false in every language, English included.
> `False` does not mean "nobody is hurt". It means **"no cue matched"**.
>
> This is the third appearance of the `2553eed` mechanism, and the first in English.
>
> ### Do not simply add the missing words and move on
>
> Adding *trapped, dying, crushed…* fixes this test and leaves the class of defect intact —
> the next missing word is a withheld ambulance nobody finds until it happens. Whatever comes
> next has to answer the general question: **on what evidence is the system entitled to say
> "nobody is hurt"?** Options worth weighing before touching code:
>
> - **Withhold only on an explicit denial** — a negated injury cue ("nobody is hurt", "koi
>   ghayal nahi"), not on the mere absence of a positive one. Narrow, and it matches how the
>   158 checkpoint FIRs actually read.
> - **Ask the model directly** rather than inferring from cues. `injured` is currently derived
>   only from `extract_v2._injured`; the model is never asked.
> - **Restrict withholding to `crime`**, i.e. accept today's over-triage for `accident`/`fire`
>   and close the 30% a different way.
>
> Re-running the suite is the check either way:
>
> ```bash
> call-agent\.venv\Scripts\python.exe call-agent\run_tests.py
> ```
>
> Needs Ollama serving and ~2 GB free. `stress_test.py` alone is 5 seconds and needs no model —
> run that first, it is the one that catches this.
>
> ### The safety property that governs the rest of the work
>
> **`None` must never withhold an ambulance.** `_injured` is now tri-state: `True` (injury
> reported), `False` (we read the text and nobody is hurt), `None` (the text contains a script
> the cue table has no vocabulary for). Only `False` withholds.
>
> This is not pedantry. `_INJURY_CUES` has no Kannada entries at all, so before Task 2 every
> Kannada call returned `False` — indistinguishable from "nobody is hurt". Gating on that
> would have withheld an ambulance from every Kannada accident, which is exactly commit
> `2553eed` (*"A stabbing in Hindi reported no injury, so no ambulance went"*) in a third
> language. A review caught a second instance of the same trap during Task 2: the original
> design used *dominant* script, so a caller saying "sir please come fast to MG Road" plus a
> Kannada injury clause resolved to Latin and returned `False`. It is now per-character — any
> unreadable script anywhere in the utterance means `None`.
>
> ### The headline number will not move until Task 5
>
> Tasks 1–3 fix the architecture and change nothing on the Kannada corpus: those records
> become `None`, and `None` dispatches. **The 30% only improves once Kannada cues exist.**
> Task 5 is explicitly gated — if held-out cue recall is under 80%, do not adopt the cues;
> ship the architecture and report the stand-down number as unchanged. Weak cues would turn
> an honest `None` into a confident, wrong `False`, and that withholds ambulances.
>
> ### Also open, unrelated to the gate
>
> **11% of the 158 records report ≥10 victims** — up to 53 — for single-vehicle checkpoint
> stops, and those alone account for 72 of the 181 ambulances. That is an extraction defect,
> independent of the gate, deliberately out of scope for this plan, and not yet measured.
>
> </details>

> **Performance numbers were corrected on 30 July.** Everything published before 27 July
> came from a 1B model that was running by accident — the backend asked for `gemma3:7b`,
> an alias pointing at the 1B. Figures here are re-measured on Gemma 3 4B. Working notes
> and the full evidence trail: `PROJECT_STATUS_LIVE.md` and `docs/analysis-2026-07/`.

## What the system is

An AI pipeline for India's 112 emergency line, in three deliberately separated parts:

1. **Call Agent (MTP-2)** — talks to the caller (ASR → LLM → TTS), extracts a structured
   incident (type, severity, location, victims, hazards, services, emotion). Handles
   English, Hinglish, and Devanagari.
2. **Resource Allocation (MTP-1)** — decides *what* to send. Unit counts come from a
   policy table learned from 329,756 real Delhi dispatches; the vehicle mix comes from
   deterministic gates over the extracted incident (with a fine-tuned Gemma-2B LoRA and a
   live Gemini path as alternatives).
3. **Coverage Optimizer** — decides *which specific ambulance, from which base*, and
   whether the full base → scene → hospital chain closes within 30 minutes. MEXCLP over
   174 real Delhi police-station zones, calibrated on the real 2018 dispatch log.

The design rule holding it together: **the language model never picks the ambulance.**
Perception is the model's job; every decision (units, vehicle, base, hospital, question
order) is a deterministic, auditable rule or solver.

## Why this problem — the measured bottleneck

From 109,945 real Delhi dispatches (Jan 2019): a human call-taker takes a **median 3.97
minutes** to turn a call into a dispatched unit. That delay is *not* congestion — call
volume swings 10.8× across the day while the delay stays flat (r = +0.025), and fleet
utilisation is only 11%. The constraint is human call processing, which is exactly what
this agent automates. (`training-kit/calibrate.py` → `build/calibration.json`.)

## Current measured performance

| Metric | Value | Source |
|---|---|---|
| Extraction field accuracy (live, ASR-degraded, local Gemma 3) | **0.79–0.84** (5 runs) | `mtp2_eval/e2e_v2_report.json` |
| Dispatch service-F1 on a perfect incident | **1.000** — every run, it is a table | same |
| Dispatch on live extraction — F1 / exact-set | **0.941–0.965 / 0.867–0.900**, tracking extraction quality | same |
| End-to-end task success, scripted calls | **0.667** (2 runs) — was 0.433 | `docs/analysis-2026-07/results/e2e_4b_AFTER_locationfix2_report.json` |
| End-to-end task success, agent may ask questions | **0.567** | `mtp2_eval/dialogue_responsive_report.json` |
| Prompt v1 → v2 task success (A/B, same harness) | 0.27 → **0.63** | `mtp2_eval/ab_extract_results.json` |
| Cue-safety scan (5,000 degraded transcripts) | **PASS** — 0 collisions, 0 type corruptions | `mtp2_eval/cue_safety.py` |
| Reads real Delhi police reports (Hindi, 154 FIRs) | **148/154 (96%)** typed correctly | `docs/analysis-2026-07/results/fir_agent1_results_v3_spellingfix.csv` |
| Reads real Bengaluru police reports (Kannada, 112 FIRs) | **108/112 (96%)** typed correctly | `docs/analysis-2026-07/results/bengaluru_agent1_results_hurt.csv` |
| Agent latency vs the 3.97-min human | **~30 s/call on a 7.4 GB laptop, ~8× faster** | `frontend/baseline.py` |

**The honest framing:** speed is solved; accuracy is the remaining work. A wrong dispatch
in two seconds is worse than a correct one in four minutes.

**Updated 30 July 2026.** End-to-end task success rose from **0.433 to 0.667**. Two causes,
both measured (`docs/analysis-2026-07/FINDINGS.md`):

1. **The model was never the one being reported.** The backend asked for `gemma3:7b`,
   an alias that resolved to the 1B. Every number published before 27 July came from the
   smallest model. On Gemma 3 4B the same harness scores 0.633 across three runs.
2. **Location extraction** was failing on speech-recogniser typos ("shopc", "hocuse").
   Fixing that took it to 0.667 across two runs.

The remaining ceiling is **not** model size — it is benchmark-label flaws (below). Of the
4 type errors in the latest 30-call run, 3 are cases where the generated ground truth
labels an injury narrative `accident` with no collision mentioned; the agent's `medical`
answer is the correct real-world reading and is deliberately not "fixed".

On **154 real Delhi FIRs** in code-mixed Hindi — a harder and more honest test than the
30 scripted calls — the agent emits a valid schema on 154/154, finds a location on
154/154, and reads 148/154 (96%) correctly as road accidents. Before the Hindi fixes that
was 105/154, with 41 crashes misread as **fires** because the Hindi for "fire" (*aag*) and
"ahead" (*aage*) were treated as the same word. That is now 1. The 148 is a full 3h 37m
re-run of all 154 on 1 August, not an extrapolation — it confirms the Devanagari spelling
fixes that the 30 July run (142/154) predated
(`docs/analysis-2026-07/results/fir_agent1_results_v3_spellingfix.csv`).

Of the 6 Delhi reports still typed wrongly, **5 contain no collision language at all** —
their `accident` label comes from the legal section filed afterwards, which the agent
never sees. One is literally *"a man is lying fallen on the main road"*, which is at
least as defensible read as `medical`. The realistic ceiling on this test is ~147/154,
not 154/154, and the measured 148 sits at it.

## It works in a city it was not built for

Every other number in this report is Delhi, which until 31 July left one question
unanswerable: **is this a working system, or a system shaped to fit the data it was
developed on?**

Agent 1 was run against **112 real Bengaluru FIRs** — a different city, a different
script (Kannada), and a worse source format (PDFs whose vowel signs and conjuncts are
broken, so the narrative itself is degraded). Nothing was tuned for any of it.

| | Delhi (154) | Bengaluru (112) |
|---|---|---|
| Language | Hindi + English | **Kannada** |
| Source | clean HTML | **PDF, damaged text** |
| Emitted valid schema | 100% | **100%** |
| Typed `accident` correctly | 96% | **96%** |
| Found a location | 100% | **100%** |

**The same score in both.** Severity behaved correctly too, and on a set with the opposite
profile: Bengaluru's records are injury cases, and the agent returned **107 `high` against
5 `critical`** — where Delhi's 68%-fatal set drew mostly `critical`. It is reading the
incident, not defaulting to a level. Results are stable across all four stations (Peenya
76/79, R.T Nagar 10/11, Rajajinagar 10/10, Malleswaram 12/12), and all 4 misreads are the
same `crime`-instead-of-`accident` pattern as Delhi's remaining 6 — a known cross-city
failure mode rather than a Delhi artefact.
(`docs/analysis-2026-07/scripts/bengaluru_agent1_test.py`, 2h 51m; results in
`docs/analysis-2026-07/results/bengaluru_agent1_results_hurt.csv`, addresses replaced by
their length under the same rule as the Delhi files.)

**One caveat, stated rather than buried:** an FIR is written by an officer afterwards, not
spoken by a caller in distress. Both tests measure reading Indian emergency language. They
do not measure handling a panicked phone call, and no data here can.

## The live call console, and what building it exposed (3 August)

A browser console now takes a call by voice: the operator speaks, local Whisper
transcribes, `question_planner` decides what is still unknown, the agent asks for it out
loud in the caller's own language, and only then does it dispatch. It runs beside the
Streamlit demo rather than replacing it (`call-agent/console/`, port 8600), and every
stage behind it is the same module the eval harness drives — nothing is scripted.

Its value was not the interface. **Driving real calls through it found eleven defects that
every existing test passed over**, and all but two were one family: this project was
written for someone TYPING Hinglish, and Whisper hands it DEVANAGARI.

| Found by | Defect | Consequence |
|---|---|---|
| A Hindi call | `_INJURY_CUES` had 4 Devanagari entries against 17 English | **A stabbing dispatched no ambulance.** Under-triage |
| The same call | `\bनहीं\b` never matches — "नहीं" ends in a combining mark, so there is no word boundary | **Hindi negation had never worked.** "nobody is injured" read as an injury; "no fire" would have rolled an engine |
| A Hindi call | `_norm` strips all non-Latin, so a Devanagari address became the empty string | No zone matched, the agent re-asked forever, **the call never ended** |
| A Hindi call | hazard cues romanised only | No fire engine for a reported petrol leak |
| A Hindi call | the agent answered a Hindi caller in English | — |
| A terse answer | `_known_victims` needs a count AND a noun | **"दो" was rejected** — the commonest answer there is |
| A **spoken** terse answer | the 3-word junk floor discarded it before the planner saw it | **Every spoken one-word answer failed.** Fixing the planner had fixed typed answers only |
| A Hinglish call | one pattern per script; "दो people" matched neither | The commonest Delhi phrasing was the one that failed |
| Whisper output | unrestricted language detection | Collapsed decodes in Kannada/Telugu on unclear audio |
| The UI | `[hidden]` beaten by `.panel{display:flex}`; "2 Polices"; "0.0 min" | — |
| The installer | `install.ps1` handed off to a path that does not exist | The one-line web installer **would have failed for the first person to use it** |

The pattern worth recording: **every one of these passed the type-checker, the linter and
all four gates that existed.** They were found by speaking to the thing. Two — the
stabbing and the spoken answer — are the class of failure this project exists to prevent,
and neither was reachable from a typed test.

The gate suite grew from four tests to **eight** in response: `junk_guard_test.py` (a
collapsed decode is refused, real speech is not), `hindi_call_test.py` (a Hindi caller
is understood, and answered, in Hindi — 101 checks) and `zone_match_test.py` (a location
the geo-engine is unsure of is not reported as certain) now run with the rest, so none of
the above can return silently.

*All eight were re-run on 6 August and pass — `cue_safety.py` 449s and `pipeline_test.py`
569s dominate the ~17-minute total. This paragraph previously said "seven", written one
commit before `zone_match_test.py` was added.*

**Ten fresh scenarios across Delhi**, none previously used, each driven to a dispatch:

| Scenario | Units | Ambulance from | ETA | 30-min chain |
|---|---|---|---|---|
| Factory fire, Okhla | 2 amb + 1 fire | GOVIND PURI | 9.7 min | closes (23.4) |
| Cardiac arrest, Dwarka | 2 amb | DWARKA-SEC-23 | under 1 min | closes (23.8) |
| Building collapse, Seelampur | 4 amb + 3 police | SHASTRI PARK METRO | 7.1 min | closes (24.0) |
| Stabbing, Lajpat Nagar | 1 amb + 2 police | AMAR COLONY | 5.3 min | closes |
| Bus crash, Pitampura | 3 amb + 2 police + 1 fire | BADARPUR | 13.3 min | closes (28.1) |
| Gas cylinder blast, Shahdara | 2 amb + 1 fire | KRISHNA NAGAR | 13.1 min | closes (25.2) |
| Minor crash, Janakpuri | 1 amb + 2 police | BINDA PUR | 7.6 min | closes (17.7) |
| Robbery, Connaught Place | 2 police, **no ambulance** | — | — | correctly declined |
| Child drowning, Saket | 2 amb | NEB SARAI | 9.6 min | closes (20.8) |
| House fire, Narela | 2 amb + 1 fire | NARELA | under 1 min | closes (15.6) |

Every ETA under 14 minutes, the chain closes on all ten, and the assigned base is local to
the incident in every case.

*This table was measured before mobilisation was counted. Adding 2.18 min to every total
moves exactly one scenario across the line: Bus crash, Pitampura goes from 28.1 to 30.3 and
now MISSES the 30-minute standard. The other nine still close — next worst is Gas cylinder
blast, Shahdara at 27.38. The longest ETA becomes 15.5 min, not 13.3. This is the same
failure the console fix addresses: a chain reported as closing when it does not.*

Counts scale with the incident — a six-casualty collapse pulls
four ambulances, a single cardiac arrest two, a robbery with no injuries none.

A complete call was also driven **entirely as audio** through the same endpoint the
browser's microphone posts to: `"…crash on Ring Road near Karol Bagh"` → `"two"` →
`"yes petrol is leaking"` → AMB-060-1 from SARAI ROHILLA, ETA 10.0 min, chain closing at
22.7, no question repeated. Whisper heard "Karol Bagh" as *"Carol Baja"* and it still
routed, because the geo-engine matches fuzzily.

*What re-running this does and does not confirm (clarified 7 August 2026). The dispatch
tuple above — AMB-060-1 / SARAI ROHILLA / 10.0 min / 22.7 — reappears in `pipeline_test.py`,
but from a **different call**: a building collapse with three casualties, not this
two-casualty crash. Both resolve to zone **KAROL BAGH**, and from that zone the nearest base
is SARAI ROHILLA at 10.0 min and the nearest hospital Sir Ganga Ram at 2.7 min **whatever
the incident is** — casualty count and hazards do not enter the ETA. So a repeat of these
numbers demonstrates that the optimizer's zone→dispatch mapping is deterministic geometry.
It is **not** a re-run of this call, and should not be read as one.

A third scenario shows the same thing from the other side. Spoken "Ring Road near Karol
Bagh", Whisper heard "Carroll Bog", and the geo-engine matched **D.B.G.ROAD at 0.63** rather
than KAROL BAGH — dispatching the same AMB-060-1 from SARAI ROHILLA, but at ETA 11.3 min
instead of 10.0. That is not a misroute: the two zones are **0.26 km apart** — DBG Road runs
through Karol Bagh — so the ambulance goes to the same place either way.

Both ETAs are the travel model applied to the base→zone distance and nothing else:

    SARAI ROHILLA -> KAROL BAGH   1.74 km  x 5.754 min/km + 0 turnout =  9.99 min  (10.0)
    SARAI ROHILLA -> D.B.G.ROAD   1.97 km  x 5.754 min/km + 0 turnout = 11.32 min  (11.3)

The 1.3-minute gap is the 0.23 km difference in how far each zone sits **from the base** —
not the 0.26 km between the zones themselves, which is a different quantity that happens to
be similar here. Casualty count, hazards and severity change how many units are sent; they
never touch the ETA.*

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
and [`docs/design/specs/2026-08-07-ambulance-turnout-in-eta-design.md`](docs/design/specs/2026-08-07-ambulance-turnout-in-eta-design.md).

## Optimizer headline results (real 2018 Delhi data)

> **⚠ Read with §"No real ambulance data" below (updated 7 August 2026).** Every figure in
> this section is a correct computation of a model whose central premise — that where an
> ambulance parks determines how fast it arrives — is **not supported** by the real Delhi
> CATS data that arrived on 7 August. On 170,842 real runs, response time is flat in
> distance (Pearson **−0.0077**). The figures are retained, not retracted; what has changed
> is what they are evidence *for*.
> See [`docs/analysis-2026-07/AMBULANCE_2018_FINDINGS.md`](docs/analysis-2026-07/AMBULANCE_2018_FINDINGS.md).

- **70 ambulances is the smallest fleet size *tested* that clears the 95% / 30-minute
  target** — and only if every OSM hospital can receive patients. The sweep runs a
  ten-point grid, `[5, 10, 15, 20, 25, 30, 40, 50, 70, 100]`: coverage is already 94.6%
  at 50 and 98.8% at 70, so the true minimum lies between 51 and 70 and **was never
  searched**. Counting only the 38 `emergency=yes` hospitals, **42.8% of demand is
  uncoverable at any fleet size** — a hospital-siting problem no fleet placement fixes.

  *Corrected 2 August: this previously read "**70 ambulances reach the 95% / 30-minute
  target**", which reads as the smallest fleet that meets the standard. It is the smallest
  on a coarse grid. The 70, the 98.8% and the 42.8% are unchanged — a full re-run of all
  eight steps on 2 August reproduced every one of them — and only the claim made about
  them has changed. The figure is also MEXCLP **expected** coverage, not the 95th-percentile
  guarantee the target names; the optimizer's own README says that must be verified in
  simulation, and the caveat was dropped on the way into this report.*
- **Static placement is worth ~26 points over random; hourly relocation is worth ~0.3.**
  Relocation only pays under scarcity (peak +1.10 points at fleet 30, fading to +0.11 at
  70). Both candidate explanations were tested, not assumed (`step6`). The 26 points is
  measured against a uniform-random baseline that uses no demand information, so it is an
  upper bound on the optimizer's advantage rather than a comparison against a competent
  naive alternative.
- Travel time is calibrated to the real log's median 6.0 min. The implied speed of
  **14.6 km/h** is *argued* to understate the true speed — the distance sample measures
  each crash to its **nearest** station, which is never longer than the trip actually
  driven — so the coverage numbers are conservative in *direction*. By how much is not
  measured.

  *Two corrections from real ambulance data, 7 August 2026. (i) It is calibrated to
  **police** dispatch times; real ambulances in the same city have a median response of
  **16.12 min**, not 6.0. (ii) The `R² = 0.958` supporting this fit comes from quantile
  matching, which returns ~0.98 even on variables with zero per-row correlation — measured
  directly on the ambulance data, where the same method gives 0.983 against a true Pearson
  of −0.0024. The fit's supporting statistic proves less than it appears to.*

  *Corrected 2 August: this previously said the implied speed is a **proven** lower bound.
  No lower-bound quantity is stored anywhere in the build, and the 20.5 km/h figure that
  carried half the supporting argument in the optimizer's README appears nowhere else in
  the repository — no script computes it and no artifact holds it — so it has been
  withdrawn as unreproducible. The direction of the bias follows from how the distance
  sample is constructed; its size was never measured. The 6.0 min and the 14.6 km/h are
  unchanged.*

## Data honesty — flaws we found and disclose rather than exploit

- **sample1000 label leakage**: the original fine-tune's 96.6% was inflated — the audit
  (`training-kit/audit.py`) shows labels appear verbatim in the inputs. The model was
  re-tuned on clean splits; the audit now runs before any training.
- **Benchmark severity re-encodes caller emotion** (a rule scoring 0.920 exists and is
  refused — it would downgrade calm callers describing dying patients).
- **Benchmark location truth is six generic nouns**; the extractor is graded against a
  target that rewards mis-geocoding, so location accuracy (0.467) is reported but not
  tuned to.
- **The 80-combination study is simulated** (calibrated profiles, no model calls) and is
  labelled as such on-screen where it is displayed.

## Safety engineering (what makes this defensible)

- **Under-triage ≠ over-triage everywhere in the code**: severity cues may only raise,
  the injury gate falls back to sending the ambulance when unsure, negation scope stops
  at clause boundaries, and the fuzzy thresholds (0.90 type / 0.78 severity) were set by
  measurement over 4,000 degraded transcripts, not by feel.
- **Anti-hallucination**: a location the caller never uttered is discarded and asked for;
  every number in the hospital pre-arrival note is computed, never generated.
- **Cue-collision scans** (`cue_safety.py`, `stress_test.py`) re-run after any cue edit —
  this is how `loot`/`look` and `beating`/`breathing` were caught before they could
  withhold an ambulance.
- **Human-in-the-loop**: the agent is recommendation-only. Every operator accept/override
  is logged with a reason (`override_log.py`); the agreement rate — with under-triage
  broken out separately — is the explicit criterion for graduating to full automation.

## What is complete

- Full end-to-end demo, verified working (2026-07-16): simulated and live modes, local
  Ollama extraction, typed and spoken (Whisper) input, clarifying-question dialogue, unit
  assignment from the optimizer's real artifacts, hospital pre-arrival, operator
  override logging. Runs fully offline with no API keys — Sarvam AI is available as an
  opt-in tickbox for Hinglish, never as a default, and the screen says when it is on.
- The complete optimizer pipeline — all eight steps, each one re-run on 2 August. Every
  artifact in `build/` is now written by a script in this repository, and every results
  file records the fingerprints of the inputs it was produced from. `check_build.py`
  reports all 8 results `CURRENT`.

  *Corrected 2 August: this previously read "The complete optimizer pipeline with **all
  build artifacts**", and that was not true when it was written. Two files sat in `build/`
  with no script anywhere that produced them: `spatial_stability.json`, and
  `alloc_static.npy` — which the live demo loads at startup, so a clean checkout that ran
  every step still could not start the demo. A third, `optimizer_results.json`, could not
  have been written by the `step5_optimize.py` in the repository: it stored keys that
  version does not emit. All three are fixed and merged to `main` on 2 August — step 5 now
  writes `alloc_static.npy`, step 6 computes the one figure `spatial_stability.json`
  uniquely held (its other values duplicated `relocation_diagnosis.json`, so the file is
  deleted), and the re-run regenerated `optimizer_results.json` from the current code.
  Documented in `docs/analysis-2026-07/results/optimizer_rerun_2026-08-02.md`.*
- The training kit (audit → prep → train → calibrate) with the leakage audit.
- Evaluation harnesses for every claim above.
- **The live call console** (`call-agent/console/`, 3 August) — voice in, dispatch out, in
  the caller's own language, with its own HTTP test suite (`console_test.py`, 7 checks)
  driving the same endpoints the browser does.
- **A setup guide for a machine with nothing on it** (`SETUP_ON_A_NEW_COMPUTER.md`) —
  written against the installer's actual source, not its documentation, which is how three
  installer defects were found. One of them meant the advertised one-line web installer
  had never been able to work: it cloned the repository and then handed off to a path that
  does not exist. It was invisible only because the raw URL 404'd while the repository
  was still private.
- **The dashboard's backend test** (`resource-allocation/.../calls_test.py`, 15 checks).
  What was there had never executed once: it imported a package that does not exist at
  runtime, sent field names the schema never had, addressed calls by an integer id where
  the routes are keyed by a uuid, and expected status codes the routes do not return. A
  test that cannot run is worse than no test — it appears in the tree as coverage that
  does not exist.

## What is honestly not done (and why code alone cannot finish it)

1. **Real 112 caller audio has never touched the system** — no such data exists here.
   All "live" runs use real models on synthetic transcripts, or the developer's own voice.

   *Two narrower gaps, both stated because they are easy to overlook inside the sentence
   above. **Spoken Hindi has never been transcribed by this system.** Every Hindi result
   in this report — extraction, dialogue, dispatch, the console — was driven from TEXT.
   There is no Hindi voice installed on the development machine to synthesise test audio
   with, and no Hindi speaker has used it, so how well Whisper hears Hindi remains an open
   question rather than a measured one. And **the browser's own microphone layer is
   unexercised**: `getUserMedia`, the silence detection that decides an utterance has
   ended, and barge-in all live in the page and need a human to grant microphone
   permission. Everything downstream of the microphone is proven on real audio; the
   capture in front of it is not.*
2. ~~**No real ambulance data**~~ — **real ambulance data arrived 7 August 2026 and made
   this worse, not better.** `datasets/ambulance-2018.xlsx` holds real Delhi CATS runs with
   coordinates and response times. Fleet size and positions are still synthesized onto
   police stations, but that is no longer an undischarged assumption — it is a **refuted**
   one: real ambulances are not based at police stations, are not based anywhere fixed
   (median run starts 9.57 km from the vehicle's own centre of operations), and their
   response time does not vary with distance (**Pearson −0.0077**, flat at ~16 min from
   0.5 km to 100 km). The optimizer's premise that placement buys response time is
   unsupported by the only real ambulance outcome data in the project.
   See [`docs/analysis-2026-07/AMBULANCE_2018_FINDINGS.md`](docs/analysis-2026-07/AMBULANCE_2018_FINDINGS.md).
3. **Stage 2 (full automation) is not earned yet** — it requires months of logged
   operator agreement in a real control room; the mechanism is built, the data is not.
4. **Extraction accuracy ceiling** — the local model is **Gemma 3 4B** on CPU (as of
   27 July; it was silently running the 1B before that, via a mis-pointed `gemma3:7b`
   alias). The architecture accepts a larger model without change. **Sarvam AI was tested
   and is not needed** — the 4B handles Hinglish adequately (17/20), and Sarvam's models
   are either far too large for this hardware or require training it cannot do.
5. **Security**: **two Google (Gemini) API keys** were committed during earlier development
   and have been **removed from every commit in this repository** — see
   `SECURITY_KEYS_TO_REVOKE.md`. The working tree and the whole history now carry
   `YOUR_GEMINI_API_KEY` placeholders, so publishing this repository exposes nothing.
   **They still need revoking**: they survive in the predecessor private repository and in
   any copy taken of it, and removing a key from a repository has never revoked it. The
   current maintainer did not create these keys and cannot revoke them; the note is written
   to be handed to whoever owns the issuing account.

   *Updated 25 August 2026: this previously read that the keys were in the history and had
   to be revoked before publishing. The first half is no longer true — the history was
   scrubbed before this repository was published, which is effective precisely because it
   happened before the first push rather than after. The second half stands, for a different
   reason than it originally gave.*

   *Corrected 31 July: this previously also claimed a GCP service-account key was
   committed. Searched across every commit — zero files contain a private key, a
   `service_account` type, or a `client_email`. There is no service-account key, and the
   claim was overstating the exposure.*

## The one-paragraph summary

The pipeline is complete and measured end-to-end on real Delhi operational data. The
bottleneck it attacks — a fixed ~4-minute human call-processing delay over 109,945 real
dispatches — is empirically proven, and the agent removes it at ~30 s/call on a 7.4 GB
laptop (~8× faster; the earlier ~100× figure was the 1B model, and the app now computes
this live from the actual run rather than quoting a stored number).
It is no longer a Delhi result: the call reader scores **96% on 154 real Delhi FIRs in
Hindi and 96% on 112 real Bengaluru FIRs in Kannada**, the second from damaged PDFs in a
script nothing was tuned for — which is what separates "this works" from "this fits the
data it was built on".
The remaining work is extraction accuracy (**0.667** end-to-end today, up from 0.433 once
the model that was actually running was corrected from 1B to 4B, and limited now by known
benchmark-label flaws rather than by model size), and the path there is quantified: real
call audio and operator-logged decisions — not more rules.
Since 3 August it also *takes* the call: a browser console in which the operator speaks,
is questioned in their own language until nothing required is missing, and gets a named
ambulance from a named base with an ETA. Building it found eleven defects — among them a
stabbing that dispatched no ambulance and a spoken "two" discarded before anything could
read it — none of which any existing test caught, because none of them could be reached by
typing. The lesson is recorded here deliberately: on this system, the failures that matter
were found by speaking to it.
