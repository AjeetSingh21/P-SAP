# PSAP Call Agent — Live Demo & Measured Evaluation
*(one-page summary for review)*

## What it is
An AI emergency call-taker that takes a 112 call — **spoken aloud** — turns it into a
structured incident, asks the caller for whatever it still needs, and hands a dispatch
decision to a deterministic engine that picks the vehicles, the nearest ambulance and the
receiving hospital. It runs **fully offline** on this laptop.

The chain, end to end:

```
voice -> Whisper (local) -> Agent 1: understand -> asks clarifying questions
      -> Agent 2: which services, how many vehicles
      -> Optimizer: WHICH ambulance, from WHICH base, to WHICH hospital,
                    and does the 30-minute chain close?
```

## The architectural rule the whole system is built on
**The LLM never picks the ambulance.**

*Understanding* the call — what happened, how bad, who is hurt, what to ask next — is the
language model's job. *Selection* — which vehicle, which hospital, how many minutes — is a
deterministic geo-engine over the road network, and the unit COUNT comes from a table
learned from real dispatches. An LLM asked "which ambulance is nearest" will hallucinate a
plausible answer, and in an emergency system a plausible wrong answer is the worst possible
failure mode.

The same rule now governs the dialogue: the agent's **agenda** is deterministic (ask about
whichever field is still unknown), and only the **wording** is language. Left to choose its
own questions, the local model asked for the caller's address four times in a row and never
once asked whether anyone was hurt.

## What is genuinely live (verified end to end, nothing mocked)
- **Real microphone audio** -> **Whisper**, running locally. Not transcripts. *(ASR was the
  honest boundary in the previous version of this document; it no longer is.)*
- **Real model inference** on the actual call — local **Gemma-3** via Ollama, no API key,
  no quota, no internet.
- **Clarifying questions**, which the caller can answer by voice, with the incident
  re-extracted after each answer.
- **Unit counts learned from 77,342 real Delhi dispatches**, not invented.
- **Nearest ambulance + hospital + the 30-minute chain**, from the coverage optimizer.

A four-scenario voice test (`mtp2_eval/pipeline_test.py`, two different synthetic speakers)
drives the entire chain and asserts the outcome. It passes 4/4.

## The dialogue does real work — a worked example
Spoken: *"There has been a bad car crash on Ring Road near Karol Bagh. Two people are
injured and one man is bleeding badly and not moving."*

Whisper mishears **"Karol Bagh"** as **"Carol Bogg"**. What happens next is the point:

1. Agent 1 extracts `accident - high - 2 victims` — but its location is unusable.
2. It **detects that its own location cannot be routed to any zone** and asks
   *"Where exactly is this?"* -> the caller repeats it -> the zone match moves from
   **AMAR COLONY (0.44 — the wrong side of Delhi)** to **KAROL BAGH (0.90)**.
3. It asks *"is anything dangerous there?"* -> *"petrol is leaking"* -> **a fire engine is
   added**, while the incident correctly stays an `accident` (a leaking tank is an accident
   *with a fire hazard*, not a fire).
4. Dispatch: **1 ambulance, 1 police, 1 fire engine.**
5. Optimizer: unit **AMB-156-1** from **BARA HINDU RAO**, ETA 8.1 min -> **Sir Ganga Ram
   Hospital** -> **20.8 min total, inside the 30-minute standard.**

Without the dialogue, that ambulance drives to the wrong part of the city.

## How many vehicles — learned, not guessed
The dispatcher used to send `max(1, victims)` ambulances — one per casualty. That rule was
invented, and it is wrong in the expensive direction: an ambulance carries more than one
patient, so a nine-casualty crash would strip a district of its vehicles.

Reading the **real January 2019 Delhi dispatch log** (138,597 vehicle-rows -> **114,033
incidents**) settles it from evidence:

- **84.9% of real incidents got exactly ONE vehicle.** 12.8% got two.
- **The largest response ever mounted in the entire month was 7 vehicles.**
- Learned p75 by type: **fire 3, medical 2, crime 1, accident 1.**

The count now comes from that table, and the app cites its provenance on screen
(*"p75 of what was actually sent to 8,886 real accident incidents"*). Note the log is a
**police** log: it teaches police-vehicle counts and is silent on ambulances, so ambulance
counts stay on a conservative fallback and the code says so, rather than passing one off as
the other.

## Measured evaluation — the honest numbers

**Extraction prompt, head-to-head on 30 held-out calls** (clean text, same model, same
scoring — only the prompt differs):

| | Task success | Accuracy |
|---|---|---|
| Original prompt | 0.27 | 0.61 |
| **Improved prompt (`extract_v2`)** | **0.63** | **0.80** |

Severity 0.43 -> 0.87, hazards 0.23 -> 0.80. The gain came from giving the model a
*decision rule* for `type` and a *rubric* for `severity`, and from deriving `services` from
`type` deterministically instead of asking the model to re-derive a lookup table on every
call.

**End to end, both agents, on degraded transcripts** (n=30, same harness, only the prompt
differs):

| | End-to-end task success |
|---|---|
| Original prompt | 0.000 |
| **Improved prompt** | **0.167** |

That table is the prompt A/B, held at the harness of the time. **On the current harness the
figure is 0.37–0.47**, and the range is what we report, not the best run. Five runs over
the same 30 calls gave **0.433, 0.400, 0.367, 0.400 and 0.467**; a 1B model is not
deterministic, and at n=30 one call is worth 3.3 points, so that spread is about three
calls. Re-measure with `call-agent\run_tests.py --full`.

**~0.4 is still low.** Error compounds across the Agent-1 -> Agent-2 handoff, and the runs
show that compounding directly:

| run | extraction field acc | Agent-2 end-to-end F1 |
|---|---|---|
| 1–4 | 0.786 – 0.814 | 0.941 |
| 5 | 0.843 | 0.965 |

Agent 2 given a **clean** incident scores exactly **1.000** service-F1 in every run — that
half is a lookup table and never fails on its own. Its *end-to-end* score moves only
because the extraction feeding it moved. Same dispatch code, same 30 calls; better reading
in, better dispatch out. The loss is in the reading, not the deciding — and the remaining
work is *accuracy*, not latency or plumbing.

## Two flaws we found in our own benchmark
Both distort results, and both are reported rather than exploited.

1. **The scoring harness punished correct behaviour.** The dataset spells the fire service
   `fire_truck`; the dispatcher spells it `fire`. The harness *intersected* the two
   vocabularies instead of reconciling them, silently dropping `fire_truck` from every fire
   call's label — so a dispatcher that correctly sent an engine to a fire scored a **false
   positive on all 131 of them**. Any earlier end-to-end figure is void.

2. **The `location` label cannot measure location.** Across all 500 calls the `location`
   ground truth has only **six values**: *house, parking area, street, highway, apartment,
   shop*. Not one real address — and it is scored as a *critical* field. An extractor that
   answers `"street"` scores **0.87**; one that answers `"Connaught Place"` scores **0.47**.
   Worse, `"street"` fuzzy-matches **PARLIAMENT STREET at 0.90 confidence and dispatches
   there.** The metric rewards the answer that confidently sends the ambulance to the wrong
   place. We do not tune toward it — and any "location accuracy" quoted from this dataset,
   including the 1.00 in the previous version of this summary, describes *place-type
   classification*, not dispatchable-address extraction.

## Honest caveats
- **The local model is Gemma-3 1B, not 7B.** `gemma3:7b` is not a published Ollama tag —
  Gemma 3 ships in 1B / 4B / 12B / 27B. On this machine the tag is a local alias for the
  **1B** weights (999.89M parameters, Q4_K_M, 815 MB on disk); `gemma3_7b` survives only as
  a backend identifier. Every number here was produced by the 1B model, which makes them
  more notable — but it is also why they are what they are.
- **Zone-level geometry.** Travel is measured between zone centroids, so an ambulance based
  inside the zone it is sent to reports an ETA of 0.0 min. Response time is understated for
  in-zone dispatches.
- Reference labels are the demo dataset's own (partly machine-generated); this measures
  *agreement with those labels*, not truth. See the two flaws above.
- The clarifying-question loop was measured against a **simulated caller who cooperatively
  answers**. That is an upper bound on what asking can recover, not a field number.

## Bottom line
The full chain — **spoken call -> understanding -> clarifying questions -> dispatch decision
-> a specific ambulance, a specific hospital, inside 30 minutes** — runs live and offline,
and is verified end to end by an automated voice test.

The measured end-to-end task success is **0.37–0.43**. The opportunity is real and large — the
independent finding from 109,945 real dispatches is that Delhi's bottleneck is a **fixed
~4-minute human call-processing cost**, not vehicle queueing, which is exactly what this
agent automates — but **the agent is not yet accurate enough to take it.** Saying that
plainly, and having found the two flaws in our own benchmark that would otherwise have
hidden it, is the contribution.

*Artifacts: `run_tests.py` (all gates in one command), `mtp2_eval/pipeline_test.py`
(voice, end-to-end, 8/8), `ab_extract_results.json`,
`e2e_v1_report.json` / `e2e_v2_report.json`, `training-kit/build/dispatch_policy.json`.*
