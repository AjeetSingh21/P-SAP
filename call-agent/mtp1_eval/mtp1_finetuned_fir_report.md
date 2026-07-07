# MTP-1 — Fine-tuned Gemma on its ACTUAL task: FIR vehicle extraction (n=141)

The model was fine-tuned on `FIR_Dataset_Cleaned.csv` (141 Delhi-Police accident FIRs) to read an incident description and output `Vehicle_Count` + `Vehicles_Assigned`. It is evaluated here **with its training prompt** on that same task.

> ⚠️ No train/test split existed, so these numbers measure **training-set fit / memorisation**, not generalisation to unseen FIRs.

## Results

| metric | value |
| --- | --- |
| format_valid_rate | 0.007 |
| vehicle_count_exact_match | 0.007 |
| vehicle_count_mae | 0.0 |
| vehicles_word_f1_mean | 0.004 |
| vehicles_exact_typeset_match | 0.0 |

- **format_valid_rate** — emitted the `Vehicle_Count:`/`Vehicles_Assigned:` schema.
- **vehicle_count_exact_match / mae** — numeric vehicle count vs ground truth.
- **vehicles_word_f1** — overlap of vehicle-type words (registration plates & digits stripped, as those are pure memorisation).

*Reads only; wrote mtp1_finetuned_fir_report.md + mtp1_finetuned_fir_percall.csv.*
