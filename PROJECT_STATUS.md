# PSAP — Project Status Report

*Updated 2026-08-01. Every number below is measured and its source file is named.*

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
   policy table learned from 77,342 real Delhi dispatches; the vehicle mix comes from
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

## Optimizer headline results (real 2018 Delhi data)

- **70 ambulances reach the 95% / 30-minute target** — if every OSM hospital can receive
  patients. Counting only the 38 `emergency=yes` hospitals, **42.8% of demand is
  uncoverable at any fleet size** — a hospital-siting problem no fleet placement fixes.
- **Static placement is worth ~26 points over random; hourly relocation is worth ~0.3.**
  Relocation only pays under scarcity (peak +1.10 points at fleet 30, fading to +0.11 at
  70). Both candidate explanations were tested, not assumed (`step6`).
- Travel time is calibrated to the real log's median 6.0 min; the implied speed is a
  proven *lower bound*, so all coverage numbers are conservative.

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
- The complete optimizer pipeline with all build artifacts.
- The training kit (audit → prep → train → calibrate) with the leakage audit.
- Evaluation harnesses for every claim above.

## What is honestly not done (and why code alone cannot finish it)

1. **Real 112 caller audio has never touched the system** — no such data exists here.
   All "live" runs use real models on synthetic transcripts, or the developer's own voice.
2. **No real ambulance data** — fleet size/positions are synthesized onto police
   stations, declared as an assumption.
3. **Stage 2 (full automation) is not earned yet** — it requires months of logged
   operator agreement in a real control room; the mechanism is built, the data is not.
4. **Extraction accuracy ceiling** — the local model is **Gemma 3 4B** on CPU (as of
   27 July; it was silently running the 1B before that, via a mis-pointed `gemma3:7b`
   alias). The architecture accepts a larger model without change. **Sarvam AI was tested
   and is not needed** — the 4B handles Hinglish adequately (17/20), and Sarvam's models
   are either far too large for this hardware or require training it cannot do.
5. **Security**: **two Google (Gemini) API keys** are in the git history — see
   `SECURITY_KEYS_TO_REVOKE.md` for exactly which, where, and why revocation rather than
   history-rewriting is the fix. The working tree is clean (placeholders), the repository
   is private, and **they must be revoked before any decision to publish it**. The current
   maintainer did not create these keys and cannot revoke them; the note is written to be
   handed to whoever owns the issuing account.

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
The remaining work is extraction accuracy (**0.667** end-to-end today, up from 0.433 once
the model that was actually running was corrected from 1B to 4B, and limited now by known
benchmark-label flaws rather than by model size), and the path there is quantified: real
call audio and operator-logged decisions — not more rules.
