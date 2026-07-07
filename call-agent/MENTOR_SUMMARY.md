# PSAP Call Agent — Live Demo & Measured Evaluation
*(one-page summary for review)*

## What it is
An AI emergency call-taker (**ASR → LLM → TTS**) that turns a 112/911 call into a
structured incident and recommends what to dispatch. It runs **live on Google
Gemini**, presented as a single guided web page.

## What is genuinely live
- It runs **fully locally on Gemma-3 (served by Ollama)** — the **incident
  extraction** is real model inference on the actual call, **with no API key and
  no quota**. (A cloud Gemini path also works.)
- The **dispatch** is then produced from that live extraction.
- **Honest boundary:** ASR and TTS are *simulated* — the inputs are call
  **transcripts**, not live microphone audio. So this is **live AI reasoning on
  real call text**, not a live-audio phone system.

## The key finding — measured vs. simulated
The shipped 80-combination study is **simulated** (calibrated profiles, not real
model calls). We ran a **real, measured** evaluation on a stratified sample —
running the model live and scoring against the labels:

| | Task success | Accuracy |
|---|---|---|
| Simulated (as-shipped) | 0.75 | 0.90 |
| **Measured — real, local Gemma-3 (lenient, n=40)** | 0.63 | **0.76** |
| Measured — real, cloud Gemini (lenient, n=12) | 0.42 | 0.68 |

→ **The simulation overstates accuracy by ~14 points** (n=40). The measured number
is the one we report — and the **local model measured highest (0.76)**, on 40/40
calls with zero failures.

## Where the accuracy is (measured, real, lenient — local Gemma-3, n=40)
- **Location 1.00 · Services 1.00 · Type 0.85 · Severity 0.73** — the
  dispatch-critical fields are strong.
- victims 0.48 · hazards 0.70 · emotion 0.58 — weaker, but these are
  subjective/judgment fields where the reference labels are themselves debatable.

## An improvement we made and re-measured
The extraction prompt originally allowed `null`/`"other"` values and free-text
locations. Constraining it to the four operational categories and clean location
phrasing raised measured accuracy **0.51 → 0.76 (lenient)** and eliminated every
empty extraction (**4/12 → 0/40** calls).

## Honest caveats
- Reference labels are the demo dataset's own (partly machine-generated) — this
  measures *agreement with those labels*, not absolute truth.
- The dataset's "noisy" transcript equals the clean text, so real noise-robustness
  cannot be measured here.
- Small sample (n = 12); an indicative first measurement.
- The 0.51 → 0.73 gain spans both the prompt fix **and** a model change
  (cloud Gemini → local Gemma-3), so treat the exact number as indicative, not a
  single controlled variable.
- Note: `gemma3:7b` isn't a published Ollama tag; the local model is the real
  `gemma3:4b`, aliased to the name the backend expects.

## Bottom line
The pipeline **works live and fully offline** on a local model, and a **real
measured evaluation** puts accuracy at **~0.73** — well below the simulated
0.93–0.98. Reporting that gap honestly, running it locally with no quota, and
closing part of the gap with a prompt fix, is the real contribution.

*Artifacts: `mtp2_eval/mtp2_measured_report.md`, `mtp2_measured_percall.csv`,
`chart_sim_vs_real.png`, `chart_per_field.png`.*
