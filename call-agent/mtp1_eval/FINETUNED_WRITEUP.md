# Evaluation of the Fine-tuned Gemma-2B Model (MTP-1)

*(Thesis subsection. Figures from the full n = 141 on-task evaluation.)*

## 1. What the model was trained to do

The MTP-1 fine-tuned model is `google/gemma-2b-it` with a LoRA adapter
(`gemma_psap_finetuned/`). Inspecting the training notebook
(`PSAP II/PSAP/preprocessing.ipynb`) shows it was trained on a **single dataset,
`FIR_Dataset_Cleaned.csv` — 141 Delhi-Police road-accident First Information
Reports (2013)** — with the format:

```
prompt   = "Incident Description: {Incident_Description}\n\nResponse:\n"
target   = "Vehicle_Count: {Vehicle_Count}\nVehicles_Assigned: {Vehicles_Assigned}"
```

Its intended task is therefore **information extraction**: read an accident
narrative and output the number of vehicles and the vehicle types (e.g.
`Vehicle_Count: 2` / `Vehicles_Assigned: MOTOR CYCLE, TRUCK`). It is *not* a
police/ambulance/fire dispatcher.

**Training configuration:** 3 epochs · 141 examples · per-device batch 1 ×
grad-accum 4 · 108 optimiser steps · LoRA r = 8, α = 32 · lr 2e-4 · max-len 512 ·
**no train/validation split and no evaluation during training**. The only signal
recorded was the training loss, which fell from 2.34 to ≈ 1.03 and **did not
converge** toward zero.

## 2. Evaluation method

The model was run locally (Apple-Silicon MPS) **with its exact training prompt**
on the FIR data, and its output parsed for the trained schema. Because no
held-out split ever existed, this is evaluated on the 141 training rows — i.e. a
**best-case memorisation test**: a well-fit model should score near-perfectly
here. Metrics: format validity, `Vehicle_Count` exact-match / MAE, and
`Vehicles_Assigned` vehicle-type word-F1 (registration plates and digits stripped,
as those are pure memorisation).

## 3. Results

| Metric | Value |
|---|---|
| **Format valid** (emitted `Vehicle_Count:`/`Vehicles_Assigned:`) | **0.7%** (1 / 141) |
| `Vehicle_Count` exact-match | 0.7% (1 / 141) |
| `Vehicles_Assigned` vehicle-type word-F1 (mean) | 0.004 |
| `Vehicles_Assigned` exact type-set match | 0.0 |

On **only one of its own 141 training examples** did the model produce the target
format at all (and on that one it did get the count right). On the remaining 140
it produced no parseable answer. Even as a memorisation test — the easiest
possible bar — the model **fails ~99.3% of the time.**

## 4. What the model actually produces

Instead of the trained schema, the model generates free-form FIR-style prose. For
example, given three training incidents it returned:

- *"…a red Haryana Roadways Volvo bus (HR-55Q-3911) struck a pedestrian… The
  injured was transported to Trauma Center Hospital by an ambulance. Response
  Summary: …"* — a re-narration, no vehicle fields.
- *"Case Summary: – Accused: Unknown – Offense: Negligence – Location: Road No. 40
  … Auto Rickshaw (TSR) …"* — a case template, not the target fields.
- *"Case Under IPC Sections 279/337 Registered … A case has been registered and I
  have commenced the investigation."*

It has clearly absorbed the FIR **domain register** — Indian Penal Code section
numbers, PCR calls, Delhi place-names, 2013 dates — confirming the adapter is
active (a base Gemma would not invent these). But it learned to *imitate the style
of FIRs* rather than to *perform the extraction task*.

## 5. Root-cause analysis

The failure is one of **ineffective fine-tuning**, not a loading or evaluation
error:

1. **Too little data:** 141 examples is far too small to teach a rigid output
   schema to a 2B-parameter model.
2. **Under-training / no convergence:** training loss plateaued at ≈ 1.0; the run
   stopped after 3 epochs / 108 steps without the loss approaching zero, so the
   target format was never firmly learned.
3. **Strong base prior:** `gemma-2b-it` is instruction-tuned to write helpful
   prose. A small (r = 8) LoRA was insufficient to override that prior, so the
   model defaults to narrating.
4. **Likely no loss masking:** training on the full `prompt + response` text
   (rather than masking the prompt tokens) dilutes the signal that the *response*
   should be the terse schema.

## 6. It also does not work as the intended dispatcher

For completeness, the model was also tested as the PSAP resource allocator the
surrounding system prompts it to be (police/ambulance/fire selection on the demo
dataset). It scored a service-selection macro-F1 of **0.459** — well below the
four baseline allocators (0.70–0.98) — dispatching police on only 2 of 92 calls
and producing no usable service on ~half of them. This reinforces the same
conclusion from the other direction: the model is not functional for the
allocation pipeline either.

## 7. Recommendations

- **More and cleaner data** (hundreds–thousands of examples), with a proper
  train/validation/test split so the model can actually be evaluated.
- **Mask the prompt tokens** in the loss so training optimises only the target.
- **Train to convergence** (more epochs / early-stopping on a validation set) and
  consider a **higher LoRA rank**.
- For a dataset this small, **few-shot prompting of a larger instruction model**
  (e.g. the GPT-4o / Gemini Flash class that won the MTP-2 evaluation) is likely
  to outperform fine-tuning a 2B model and is the recommended path.

## 8. Threats to validity & conclusion

The evaluation uses the training rows themselves (no held-out set existed);
this can only *overstate* performance, yet the model still fails ~99% of the
time, so the conclusion is robust. **The fine-tuned Gemma-2B model does not
perform its target task; the fine-tuning as configured was insufficient.** This
is a clear, reproducible negative result and, together with the MTP-2 finding
that large hosted models dominate, supports using a larger reasoning model with
few-shot prompting rather than a small local fine-tune for the PSAP pipeline.
