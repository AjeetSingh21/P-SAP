# MTP-1 — Fine-tuned Gemma allocator benchmark (200 demo calls)

The fine-tuned Gemma-2b LoRA model (the actual MTP-1 thesis model) was run locally and scored on **service selection** — the only axis fairly comparable to the four baselines, since it emits neither an incident class nor unit counts.

## 1. Fine-tuned model — service selection

| service | precision | recall | f1 |
| --- | --- | --- | --- |
| police | 1.0 | 0.022 | 0.043 |
| ambulance | 0.926 | 0.314 | 0.469 |
| fire | 0.761 | 1.0 | 0.864 |

- **Macro-F1:** 0.459  ·  **Exact service-set match:** 0.14  ·  **Mean Jaccard:** 0.27

## 2. Fine-tuned model — output quality (free-form text)

| metric | value |
| --- | --- |
| well_formed_rate | 0.295 |
| hallucinated_unit_rate | 0.66 |
| schema_leak_rate | 0.305 |
| count_mismatch_rate | 0.395 |
| no_service_rate | 0.56 |

*well_formed = names a real service, no schema leak, no hallucinated unit.*

## 3. Reference — baselines' service selection

> ⚠️ Measured on the separate 200-case `Models Predictions.csv` (different cases + label scheme), so treat as a reference band, not a same-rows comparison.

| model | police_f1 | ambulance_f1 | fire_f1 | macro_f1 | exact_set_match |
| --- | --- | --- | --- | --- | --- |
| Gemma3 | 0.994 | 0.984 | 0.975 | 0.984 | 0.94 |
| Llama2 | 0.974 | 0.946 | 0.954 | 0.958 | 0.85 |
| Mixtral2 | 0.786 | 0.696 | 0.649 | 0.71 | 0.27 |
| DeepSeekR1 | 0.778 | 0.692 | 0.634 | 0.701 | 0.22 |
| **Fine-tuned Gemma-2b** | 0.043 | 0.469 | 0.864 | **0.459** | 0.14 |

*Reads only; wrote mtp1_finetuned_report.md + mtp1_finetuned_percall.csv.*
