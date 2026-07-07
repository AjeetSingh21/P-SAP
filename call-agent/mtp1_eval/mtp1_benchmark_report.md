# MTP-1 Resource Allocation — Benchmark (200 cases)

Scored from `Models Predictions.csv` (model predictions vs. ground truth). No model was re-run; these are the recorded predictions.

## Leaderboard (ranked by macro-F1)

| index | model | incident_accuracy | incident_macro_f1 | incident_macro_auc | units_overall_mae | police_mae | ambulance_mae | fire_mae | coverage_rate | safety_cost_per_call |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Gemma3 | 0.955 | 0.952 | 0.961 | 0.028 | 0.015 | 0.03 | 0.04 | 0.993 | 0.165 |
| 2 | Llama2 | 0.915 | 0.912 | 0.944 | 0.12 | 0.125 | 0.12 | 0.115 | 0.94 | 1.08 |
| 3 | Mixtral2 | 0.845 | 0.845 | 0.893 | 1.2 | 1.3 | 1.095 | 1.205 | 0.713 | 8.36 |
| 4 | DeepSeekR1 | 0.755 | 0.748 | 0.82 | 1.178 | 1.285 | 1.15 | 1.1 | 0.708 | 8.375 |

## Incident-type classification (per class)


### Gemma3
| index | precision | recall | f1 | auc |
| --- | --- | --- | --- | --- |
| normal | 0.913 | 0.955 | 0.933 | 0.957 |
| injury | 0.945 | 0.929 | 0.937 | 0.939 |
| accident | 1.0 | 0.974 | 0.987 | 0.987 |

### Llama2
| index | precision | recall | f1 | auc |
| --- | --- | --- | --- | --- |
| normal | 0.845 | 0.909 | 0.876 | 0.922 |
| injury | 0.893 | 0.893 | 0.893 | 0.927 |
| accident | 1.0 | 0.936 | 0.967 | 0.983 |

### Mixtral2
| index | precision | recall | f1 | auc |
| --- | --- | --- | --- | --- |
| normal | 0.733 | 0.833 | 0.78 | 0.841 |
| injury | 0.817 | 0.875 | 0.845 | 0.901 |
| accident | 1.0 | 0.833 | 0.909 | 0.936 |

### DeepSeekR1
| index | precision | recall | f1 | auc |
| --- | --- | --- | --- | --- |
| normal | 0.627 | 0.636 | 0.632 | 0.714 |
| injury | 0.636 | 0.75 | 0.689 | 0.79 |
| accident | 1.0 | 0.859 | 0.924 | 0.955 |

## Safety view (under- vs over-dispatch)

| index | coverage_rate | under_units_total | over_units_total | safety_cost_per_call |
| --- | --- | --- | --- | --- |
| Gemma3 | 0.993 | 4.0 | 13.0 | 0.165 |
| Llama2 | 0.94 | 36.0 | 36.0 | 1.08 |
| Mixtral2 | 0.713 | 238.0 | 482.0 | 8.36 |
| DeepSeekR1 | 0.708 | 242.0 | 465.0 | 8.375 |

*Safety cost = (5.0×missing units + 1.0×spare units) per call; coverage = share of (case × service) where enough units were sent.*
