# MTP-2 Call Agent — measured vs simulated (n=40)

Real extraction: **gemma3_7b (local via Ollama)** on the clean conversation. Failed calls: 0.

## Headline

| index | Task success | Accuracy |
| --- | --- | --- |
| Simulated (as-shipped) | 0.750 | 0.900 |
| REAL — strict match | 0.225 | 0.639 |
| REAL — lenient match | 0.625 | 0.761 |

**Simulated overestimates accuracy by ~13.9%** vs the real (lenient) measurement.

## Per-field accuracy

| index | simulated | real_strict | real_lenient |
| --- | --- | --- | --- |
| type | 0.925 | 0.850 | 0.850 |
| severity | 0.925 | 0.725 | 0.725 |
| location | 1.000 | 0.975 | 1.000 |
| services | 0.900 | 0.400 | 1.000 |
| victims | 0.850 | 0.475 | 0.475 |
| hazards | 0.875 | 0.475 | 0.700 |
| emotion | 0.825 | 0.575 | 0.575 |

## Caveats (be honest in the thesis)

- Ground-truth labels are the demo dataset's (partly heuristic), so this measures *agreement with those labels*, not perfect truth.
- The dataset's 'noisy' transcript is identical to the clean text, so real robustness (clean vs noisy) cannot be measured here.
- Sample is small (free-tier limits); treat as an indicative first measurement.
