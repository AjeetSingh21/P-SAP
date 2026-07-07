# MTP-1 — Properly Re-fine-tuned Models: Held-out Comparison

**Dataset:** `Text Analyzer/Data/sample1000.xlsx` — 1000 Delhi dispatch records: `incident_description` → `Nature of call` (33 classes), `vehicle_count`, `vehicles` (15 unit call-signs).
**Split:** 794 train / 206 test, stratified by nature (shared by both models). Label space taken from train only.

## Results (held-out test)

| Model | Nature acc | Nature macro-F1 | Count acc | Vehicles F1 | Format-valid |
|---|---|---|---|---|---|
| **Majority baseline** | 0.374 | — | 0.874 | — | — |
| **MPNet encoder** (3-head) | 0.893 | 0.435 | 0.874 | 0.075 | n/a |
| **Gemma-2b LoRA** (re-tuned, prompt-masked) | 0.966 | 0.905 | 0.961 | 0.961 | 1.0 |

## The point of this experiment

The **original** fine-tuned Gemma-2b (141 FIRs, no split, **no prompt-token masking**, 3 epochs) scored **format-valid = 0.007** — it never even produced the target schema. This run fixes the setup (794 rows, real split, prompt-masking, r=16) and re-tests the *same base model*.

**Verdict:** the original failure was **setup, not the model** — with proper training the same gemma-2b now produces valid output 100% of the time (vs 0.7% before) and reaches nature acc 0.966.

## Honest caveats

- **Nature is imbalanced** (QUARREL ≈ 38%): accuracy flatters; macro-F1 is the fair number (rare classes have too few rows to learn).
- **`vehicle_count` is near-degenerate** — 87% of rows are `1`, so the majority baseline already scores ~0.87; treat count as a sanity check, not a win.
- **`vehicles` code is leaky** — the call-sign (e.g. *EGL*) appears verbatim in the description text, so predicting it is closer to copying than reasoning.
- **Descriptions look partly templated/synthetic**, and the labels carry noise (e.g. a pedestrian-and-bicycle accident labelled *MISCELLANEOUS*).

So the **substantive, defensible comparison is nature-of-call (acc + macro-F1) vs the 0.374 majority baseline**.

## Generalization to REAL Delhi FIR narratives (out-of-distribution)

The Gemma model (trained only on *synthetic* sample1000 text) was run on **200 real, untemplated** Delhi FIR accident narratives from `Police Data_Delhi.xlsx` — a genuine OOD test.

- **Format-valid rate: 100%** — it still emits clean schema on real text it never saw (vs 0.7% for the original model).
- **Recognised-as-accident rate: 85%** — captures the category on most real narratives; errors on ambiguous phrasing (e.g. *“…resulting death”* → MURDER).
- **Vehicle field does NOT transfer** — the call-sign was a templated/leaked feature; on real text the model emits defaults/copied words. Confirms it was surface pattern, not reasoning.

**Takeaway:** proper fine-tuning transfers the *output format* robustly (100% even OOD) and the *incident category* moderately; the leaked vehicle field is the honest weakness. This is real, if imperfect, generalization.