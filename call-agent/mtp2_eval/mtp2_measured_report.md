# MTP-2 Call Agent — measured vs simulated (n=40)

Real extraction: **Gemma-3 1B, local via Ollama** on the clean conversation. Failed calls: 0.

> **On the model name.** The backend identifier is `gemma3_7b`, but the model served is
> Gemma-3 **1B** — `ollama show` reports 999.89M parameters, Q4_K_M (815 MB). Gemma 3 has
> no 7B variant; the `gemma3:7b` tag is a local alias for the 1B weights, created so the
> backend's hardcoded tag would resolve. Every number below was produced by the 1B model.
> `gemma3_7b` remains only as a code identifier and is not a claim about model size.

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

> ### ⚠️ The `location` row does not mean what it looks like
> **Do not quote location 1.000 as evidence the agent can find an address.** The demo
> dataset's `location` ground truth has only **six distinct values across all 500 calls** —
> *house* (96), *parking area* (87), *street* (87), *highway* (79), *apartment* (77),
> *shop* (74). **Not one real address.** The field is a place-TYPE classifier, and a 1.000
> means the extractor successfully echoed a generic noun.
>
> This is not a harmless scoring quirk. Measured on the same calls: an extractor answering
> `"street"` scores **0.87**, while one answering `"Connaught Place"` scores **0.47** — and
> `"street"` fuzzy-matches **PARLIAMENT STREET at 0.90 confidence** in the dispatcher's zone
> gazetteer, which would dispatch an ambulance there **without asking the operator to
> confirm**. The metric rewards the answer that confidently mis-geocodes the vehicle.
>
> Location quality is therefore reported as the **zone-match rate** (can the geo-engine
> actually route there?), not from this field. Tuning `location` toward these labels would
> fit the generator and make the agent worse at the job.

## Caveats (be honest in the thesis)

- Ground-truth labels are the demo dataset's (partly heuristic), so this measures *agreement with those labels*, not perfect truth.
- The dataset's 'noisy' transcript is identical to the clean text, so real robustness (clean vs noisy) cannot be measured here.
- Sample is small (free-tier limits); treat as an indicative first measurement.
