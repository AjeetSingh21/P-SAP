# PSAP — handover

Written for the developer taking this over. It assumes you have not seen the project
before. Read this first; it routes you to the deeper documents rather than repeating them.

- [`README.md`](README.md) — what the system is, how to install and run it
- [`HOW_TO_RUN.md`](HOW_TO_RUN.md) — every runnable component, one section each
- [`PROJECT_STATUS.md`](PROJECT_STATUS.md) — the measured results and their sources
- [`PROJECT_STATUS_LIVE.md`](PROJECT_STATUS_LIVE.md) — the working log: decisions, dead
  ends, and why each was closed
- [`SETUP_ON_A_NEW_COMPUTER.md`](SETUP_ON_A_NEW_COMPUTER.md) — a machine with nothing on it
- [`SECURITY_KEYS_TO_REVOKE.md`](SECURITY_KEYS_TO_REVOKE.md) — credentials, and what still needs revoking

> **Before you try to reproduce anything:** roughly 1.5 GB of this project is deliberately not
> in the repository, including every dataset. `git clone` is enough to run the demo, not to
> verify a number. See [what is not in this repository](#what-is-not-in-this-repository--about-15-gb-deliberately).

**There are 46 markdown documents in this repository, and they are not equally current.**
Read in this order, and trust them in this order:

| Document | What it is | Trust |
|---|---|---|
| `PROJECT_STATUS.md` | opens with a dated "where this stands right now" block | **the authority on current state** |
| this file | orientation and routing | second — if it disagrees with the above, that one wins |
| `docs/design/plans/*.md` | detailed implementation plans, one per feature | authoritative on *intent*; check the tree for whether they landed |
| `docs/design/specs/*.md` | the design decision behind each plan | why, not what |
| `docs/analysis-2026-07/FINDINGS.md` | the evidence audit behind the published claims | authoritative on *evidence* |
| `PROJECT_STATUS_LIVE.md` | the working log — decisions, dead ends, why each closed | **a log, not a status** — its to-do lists go stale |
| everything under `call-agent/`, `coverage-optimizer/` | component-level READMEs and reports | scoped to their folder |

The trap: `PROJECT_STATUS_LIVE.md` is 868 lines and reads like a status document, but its
"what to do next" lists are dated entries that later work has often already closed. Check the
dated header in `PROJECT_STATUS.md` before believing any to-do anywhere.

---

## 0. Do these two things first

Neither is code. **This repository is public**, which is what makes them worth doing now
rather than eventually.

1. **Get four credentials revoked.** Two Google (Gemini) API keys, a Hugging Face access
   token, and a Sarvam AI key were committed during earlier development. All four have been
   removed from every commit in this repository — the affected files carry
   `YOUR_GEMINI_API_KEY`, `YOUR_HUGGINGFACE_TOKEN` and `YOUR_SARVAM_API_KEY` placeholders in
   the working tree and in all history behind them, so **nothing here exposes them**.

   They still need revoking, because they survive in the private repository this one succeeds
   and in any copy taken of it. Removing a key from a repository has never revoked it.
   `SECURITY_KEYS_TO_REVOKE.md` lists which is which and where each is revoked; the Gemini
   pair belongs to an account the previous maintainer never controlled, so that part is
   written to be forwarded.

   Two of the four were found only when GitHub's push protection rejected the first attempt
   to publish. The audit before it searched for Google key formats and found exactly those.
   If you audit this repository again, scan for credential **shapes** across every format —
   and treat notebooks with suspicion: three of the four were in `.ipynb` files, one inside a
   commented-out line.

2. **Bring your own credentials for two optional paths.** Two live credential files used to
   sit in this folder — a `.env` holding a `SARVAM_API_KEY`, and a Google service-account
   JSON under `resource-allocation/`. Neither was ever committed, and **both were moved out
   of the project on 25 August 2026**, because `.gitignore` does not apply to a ZIP and this
   project is handed over as one. They were the previous maintainer's personal credentials
   and are deliberately not part of the handover.

   Nothing you need for the demo depends on them — it runs fully offline on a local model.
   Two optional paths do:

   | What it enables | Needs | Used by |
   |---|---|---|
   | Sarvam AI for Hinglish calls — an opt-in tickbox, off by default | `SARVAM_API_KEY` in a `.env` at the repo root | `frontend/sarvam_asr.py`, `frontend/sarvam_llm.py`, `frontend/run_allocator_server.py`, `mtp2_eval/sarvam_asr_test.py`, `training-kit/hinglish_test.py` |
   | the social/call integration | a Google service-account JSON | `resource-allocation/call.py` |

   Provision your own if you want either. Note the project's own finding: **Sarvam was tested
   and is not needed** — the local 4B handles Hinglish adequately (17/20).

   ⚠️ **If you ever put a credential back in this folder, keep it out of any archive you
   share.** `.gitignore` protects commits, not ZIPs, and a folder ZIP is what the README
   recommends for handover.

The distinction between the two items above matters and is easy to get backwards. The Gemini
keys were **already committed**, so scrubbing this repository cannot make them safe and only
*revocation* does. The two credential files were **never committed**, so revoking them was never
the point — keeping them out of the copy you hand over was, and that is now done.

---

## 1. What the system is

An AI pipeline for India's 112 emergency line. A call comes in; the system transcribes it,
understands it, decides what to send, and decides which specific vehicle goes from which
base to which hospital — then tells the hospital before the ambulance arrives.

It is built as **three deliberately separated parts**, and the separation is the main
design idea in the project:

```
  caller audio
       │
       ▼
┌──────────────────┐   ASR → LLM → TTS
│  1. Call Agent   │   extracts a structured incident:
│     (MTP-2)      │   type, severity, location, victims, hazards, services, emotion
└────────┬─────────┘
         │  incident record
         ▼
┌──────────────────┐   deterministic policy table learned from
│  2. Resource     │   329,756 real Delhi dispatches
│     Allocation   │   decides WHAT to send (ambulance / PCR / fire)
│     (MTP-1)      │
└────────┬─────────┘
         │  unit counts + vehicle mix
         ▼
┌──────────────────┐   MEXCLP over 174 real Delhi police-station zones
│  3. Coverage     │   decides WHICH ambulance, from WHICH base,
│     Optimizer    │   and whether base → scene → hospital closes in 30 min
└──────────────────┘
```

**The rule holding it together: the language model never picks the ambulance.**
Perception is the model's job. Every *decision* — units, vehicle, base, hospital, the order
questions get asked in — is a deterministic, auditable rule or a solver. An LLM has no basis
for choosing a vehicle, and a solver has no basis for reading a transcript. If you change
one thing about the architecture, do not change this; the auditability of the dispatch
decision is what makes the system defensible in a control room.

### Why this problem

From 109,945 real Delhi dispatches (Jan 2019), a human call-taker takes a **median 3.97
minutes** to turn a call into a dispatched unit. That delay is not congestion: call volume
swings 10.8× across the day while the delay stays flat (r = +0.025), and fleet utilisation
is only 11%. The bottleneck is human call processing — which is exactly what agent 1
automates. The agent does it in ~30 s/call on a 7.4 GB laptop.

Computed by `training-kit/calibrate.py` → `build/calibration.json`.

---

## 2. The three components, and where their code lives

### Agent 1 — Call Agent (`call-agent/`)

The demo everyone will ask you to show. Streamlit app, ASR × LLM × TTS.

| Path | What it is |
|---|---|
| `call-agent/frontend/streamlit_app.py` | the demo UI |
| `call-agent/frontend/extract_v2.py` | the extraction prompt — **the highest-leverage file in the repo** |
| `call-agent/frontend/asr.py` | Whisper (faster-whisper) speech recognition |
| `call-agent/frontend/question_planner.py` | decides what to ask when a required field is missing |
| `call-agent/frontend/prearrival.py` | the hospital pre-arrival message |
| `call-agent/frontend/baseline.py` | computes the live latency figure the UI shows |
| `call-agent/console/` | the live browser call console (voice in, dispatch out) |
| `call-agent/call_agent_system/` | current backend |
| `call-agent/MTP2/call_agent_system/` | original as-submitted snapshot — kept on purpose |

The model is **Gemma 3 4B** via Ollama, running locally. Note the alias trap in §6.

### Agent 2 — Resource Allocation (`resource-allocation/`)

Decides *what* to dispatch. In the demo this is a **deterministic table**, not a model —
its counts were learned from 329,756 real Delhi dispatches. The policy is keyed on type
**and** severity, so a shooting (`crime|critical`) gets 3 vans while a robbery
(`crime|high`) gets 2.

| Path | What it is |
|---|---|
| `resource-allocation/Agent_allocator.PY`, `Predict.py` | the allocator |
| `call-agent/frontend/dispatch_policy.py` + `dispatch_policy*.json` | the policy table the demo actually uses |
| `resource-allocation/gemma_psap_finetuned/` | fine-tuned Gemma-2B LoRA — an *alternative*, not the default |
| `resource-allocation/emergency-dashboard/` | FastAPI + React dashboard |

The safety setting is **p90**, decided 30 July: it cuts under-dispatch from 11.4% to 2.9%,
at the cost of over-sending on 73% of calls. That trade was made deliberately — in this
domain, sending too much is recoverable and sending too little is not.

### Agent 3 — Coverage Optimizer (`coverage-optimizer/`)

MEXCLP over 174 real Delhi police-station zones, calibrated on the real 2018 dispatch log.
An eight-step pipeline; each step writes into `build/` and `figures/`.

```
step1_build_demand.py   step2_fetch_hospitals.py   step3_traveltime.py
step4_coverage_map.py   step5_optimize.py          step6_why_relocation_fails.py
step7_real_fleet.py     step8_queueing.py
```

`check_build.py` verifies all 8 results are `CURRENT` — every artifact records fingerprints
of the inputs it came from, so a stale build is detectable rather than silent. Run it after
any change to inputs. The demo reads these artifacts through
`call-agent/frontend/fleet_dispatcher.py`.

---

## 3. What the numbers are, and how much to trust them

| Metric | Value | Source |
|---|---|---|
| Extraction field accuracy (live, ASR-degraded) | **0.79–0.84** (5 runs) | `mtp2_eval/e2e_v2_report.json` |
| Dispatch service-F1 on a perfect incident | **1.000** — it is a table | same |
| Dispatch on live extraction — F1 / exact-set | **0.941–0.965 / 0.867–0.900** | same |
| End-to-end task success, scripted calls | **0.667** (was 0.433) | `docs/analysis-2026-07/results/e2e_4b_AFTER_locationfix2_report.json` |
| End-to-end, agent may ask questions | **0.567** | `mtp2_eval/dialogue_responsive_report.json` |
| Prompt v1 → v2 task success (A/B) | 0.27 → **0.63** | `mtp2_eval/ab_extract_results.json` |
| Cue-safety scan (5,000 degraded transcripts) | **PASS** — 0 collisions | `mtp2_eval/cue_safety.py` |
| Real Delhi police reports, Hindi | **148/154 (96%)** | `fir_agent1_results_v3_spellingfix.csv` |
| Real Bengaluru police reports, Kannada | **108/112 (96%)** | `bengaluru_agent1_results_hurt.csv` |
| Latency vs the 3.97-min human | **~30 s/call, ~8× faster** | `frontend/baseline.py` |

**The honest framing, and please keep it:** *speed is solved; accuracy is the remaining
work.* A wrong dispatch in two seconds is worse than a correct one in four minutes.

**What is real data and what is not** — this is the thing to be careful about when you
present this work:

- **Real:** the Delhi dispatch logs (329,756 / 109,945 rows), the 154 Delhi FIRs in Hindi,
  the 112 Bengaluru FIRs in Kannada, the 174 police-station zones, `ambulance-2018.xlsx`.
- **Not real:** the 30 scripted benchmark calls, the Hinglish test set (synthetically
  authored, keeping English place names — a fair but gentle test), fleet size and base
  positions.
- **Never touched the system at all:** real 112 caller audio. Every "live" run uses real
  models on synthetic transcripts or the developer's own voice.

The Bengaluru result is the one that matters most for credibility: Kannada, from damaged
PDFs, in a script nothing was tuned for. It is what separates "this works" from "this fits
the data it was built on".

### Reproducing the numbers

```bash
call-agent\.venv\Scripts\python.exe call-agent\run_tests.py
```

**Eighteen gates**, registered in `run_tests.py`'s `GATES` list, plus `e2e_live.py` which
reports without a pass mark (a small model moves a point or two between runs, so judging it
would be false precision). The ones worth knowing by name:

| Test | Proves | Expect |
|---|---|---|
| `stress_test.py` | 28 hostile cases: garbage, contradictions, Hindi, "nobody is hurt" | 28/28, ~5 s, **no model needed** |
| `pipeline_test.py` | voice in → ambulance out, real speech through real Whisper | 8/8 (~3 min) |
| `cue_safety.py` | 5,000 ASR-degraded transcripts, dangerous cue collisions | PASS (~6 min) |
| `standdown_gate_test.py` | the injury gate withholds only on an explicit `False` | 10/10 |
| `cue_reachability_test.py` | every cue in the table can actually fire in its own script | PASS |
| `turnout_test.py` | the 2.18-min mobilisation constant reaches every ETA, and unit choice does not move | PASS |
| `road_enable_test.py`, `road_parity_test.py`, `road_perunit_test.py` | the road-distance path | PASS |
| `provenance_honesty_test.py` | build artifacts cannot go silently stale | PASS |
| `e2e_live.py` | accuracy against ground truth, 30 calls | report (~11 min) |

**Run `stress_test.py` first.** It takes five seconds, needs no model, and it is the gate that
caught the most dangerous regression in this project's history — a change that would have
withheld an ambulance from *"someone is trapped and dying"*. If a change of yours breaks one
thing, this is the one you want it to be.

If you add a gate, register it in `GATES` **and** update the docstring count in
`run_tests.py` — that count has been wrong twice.

---

## 4. What is left

*State as of the last engineering commit, **9 August 2026** (`c88e7d4`). Everything committed
after that date is repository hygiene — documentation and credential cleanup — not project
work. `PROJECT_STATUS.md` opens with the same date and is the authority; if this section and
that one ever disagree, believe that one.*

### Designed, planned in detail, and only half built — start here

**Road routing, tasks 3–5 of five.**
[`docs/design/plans/2026-08-09-road-routing.md`](docs/design/plans/2026-08-09-road-routing.md)
(1,421 lines) replaces straight-line distance with real road-network distance everywhere the
system quotes one. The console and app half **landed**: `frontend/road_eta.py` exists with
`enabled()`/`status()`, and three of its gates are registered and passing. The optimizer half
**did not**:

| Planned | State |
|---|---|
| `coverage-optimizer/road_matrix.py` — OSRM `/table` wrapper, chunked, resumable cache, refuses to bulk-hit the public server | **absent** |
| `step3_traveltime.py` road arm, re-fitting the quantile calibration against road km into `build/road/` | **absent** |
| Steps 4–8 re-run against both builds, delta published | **not done** |

This is the largest piece of designed-but-unbuilt work in the repository, and the plan is
executable as written. Two constraints from it that are easy to get wrong: the road arm writes
to `build/road/` and **never** to `build/`, so existing optimizer results stay valid; and OSRM
takes `lon,lat`, the opposite order to every CSV here.

### The stand-down question — answered on 9 August, and the answer is uncomfortable

**Do not re-open this as though it were pending work.** An earlier draft of this document said
the stand-down test was the one thing left. That was three weeks out of date.

It was run on 8 August against 158 Bengaluru FIRs in which nobody was hurt, and the system
**failed it**: 48/158 (30%) correctly withheld, 110 crews dispatched to a drunk-driving
checkpoint. Extraction was not at fault — it got the safety-critical field right 158/158. The
dispatch gate never read it, because `"ambulance" in services` derives from incident *type* and
short-circuited the injury check.

The fix landed across tasks 1–4 (`b852c94`, `f5cc663`, `08d9825`, `50ba59a`), and **the measured
stand-down went down, from 31% to 17/157 (11%)**. That is the finding, not a regression: the
original 30% was withholding ambulances on a signal that was never earned. The governing rule
now is that `_injured` is tri-state and **only an explicit `False` withholds** — `None`
("no vocabulary for this script") must never withhold. Task 5 was closed as *do not adopt*.

### The real blocker on that number

**The Bengaluru FIR PDFs have a broken `ToUnicode` cmap.** Every combining vowel sign and virama
extracts as a base consonant, so `ಕನ್ನಾಟಕ` arrives as `ಕರರರಟಕ`. Across an 80-file sample the
well-formed spellings of *accident, injury, hospital, collision* — including `ಗಾಯ`, the exact
word being hunted — appear in **0 of 80**.

Task 4 derived Kannada cues from those files and measured 37/37 (100%) held-out recall. That
number is **invalid**: the cues were matched against more output from the same broken extractor,
and real caller transcripts are well-formed Unicode in which not one of those strings can occur.
Adopting them would have converted an honest `None` into a confident, wrong `False` — which
withholds ambulances.

So the stand-down number stays unearned until the text layer is fixed: a different extractor,
OCR, or the source's legacy-font mapping. **That is the next real piece of work**, and note that
`cue_reachability_test.py` cannot catch this class of problem — it feeds each cue back through
`_injured`, so a mangled cue matches itself and passes.

### Open, measured or not, in rough priority order

1. **The victim-count extraction defect.** 11% of the 158 records report **≥10 victims** — up to
   53 — for single-vehicle checkpoint stops, and those alone account for 72 of the 181
   ambulances. Not yet measured. It matters *more* since the gate change: with `_injured`
   returning `None` on Kannada, `hurt` falls back to `victims > 0`, so an invented victim count
   is what dispatches.

2. **Three Delhi police stations have no coordinates anywhere in the project** — LAXMI NAGAR,
   MOHAN GARDEN, KALINDI KUNJ are absent from `PSLL.xlsx`, so an address in those areas cannot
   resolve to a zone. Deriving them from CATS was **tried and refused**: a positive control gave
   4.7 km median error, 23.6 km worst, and at the fitted 5.754 min/km that fabricates ~27 minutes
   of ETA. `zones.csv` holding 174 is correct for its source; the source is what is short.

3. **Real 112 caller audio has never touched the system.** Two narrower gaps hide inside this and
   are easy to miss:
   - **Spoken Hindi has never been transcribed by this system.** Every Hindi result anywhere in
     these documents was driven from *text*. There is no Hindi voice on the dev machine to
     synthesise test audio with. How well Whisper hears Hindi is an open question, not a
     measured one.
   - **The browser microphone layer is unexercised.** `getUserMedia`, the silence detection that
     ends an utterance, and barge-in all need a human to grant mic permission. Everything
     downstream of the microphone is proven on real audio; the capture in front of it is not.

4. **The optimizer's core premise is refuted by the only real ambulance outcome data here.**
   `datasets/ambulance-2018.xlsx` shows ambulances are not based at police stations, are not
   based anywhere fixed (median run starts 9.57 km from the vehicle's own centre of operations),
   and their response time **does not vary with distance** — Pearson −0.0077, flat at ~16 min
   from 0.5 km to 100 km. The optimizer assumes placement buys response time. Read
   [`AMBULANCE_2018_FINDINGS.md`](docs/analysis-2026-07/AMBULANCE_2018_FINDINGS.md) before any
   further optimizer work. This is an honest negative result, not a bug.

5. **Full automation (Stage 2) is not earned.** It needs months of logged operator agreement in a
   real control room. The mechanism is built; the data is not.

6. **Extraction accuracy** is limited by *benchmark-label flaws*, not model size. Of the 4 type
   errors in the latest 30-call run, 3 are cases where the generated ground truth labels an
   injury narrative `accident` with no collision mentioned; the agent's `medical` reading is
   better and is deliberately not "fixed". Of the 6 Delhi FIRs still typed wrongly, 5 contain no
   collision language at all. **The realistic ceiling is ~147/154 and the measured 148 sits at
   it — do not chase 154/154**, you would be fitting to broken labels. Sarvam was tested and is
   not needed (the 4B handles Hinglish at 17/20).

### One decision is waiting for a person, not for code

**The learned ambulance count says 1. The live rule sends up to 3. Nobody has decided.**

`training-kit/learn_dispatch_policy.py` learned ambulance counts from 59,241 real Delhi CATS
incidents at p90. **Every single cell came out 1** — accident/high (29,526 incidents),
fire/emergency, crime/high, all of them. Under-dispatch at p90 is 2.12%.

The live rule in `dispatch_policy.py::_fallback_ambulances` is hand-written:

```python
n = 1 if victims <= 1 else ceil(victims / 2)
if severity == "critical": n += 1
```

A 4-casualty critical crash gets **3**. Real Delhi CATS sent **1**.

This was deliberately **not** put live. `frontend/dispatch_policy.json` still holds the
police-derived policy. The reasoning, and it is worth preserving: the rule was validated on
31 July against 2,296 real crashes and passed at 2.5% — but that test asked only *"would it
have carried everyone who needed carrying?"*, i.e. it tested **under**-provisioning. Nobody
tested the other direction, and that is the direction it is wrong in.

The argument against simply adopting 1: CATS may have sent one ambulance because one was
*free*, not because one *sufficed*. This dataset cannot separate clinical need from fleet
scarcity, and §3 of `AMBULANCE_2018_FINDINGS.md` gives direct reason to think availability is
the binding constraint. **"The data says 1" is not the same as "1 is correct."** The recorded
recommendation is to keep over-dispatching and record *this* as the reason — but it is a
life-safety judgement, so it belongs to a person who is willing to own it.

### Two small, precisely-specified items left over from the optimizer audit

Both are recorded in `FINDINGS.md` §8.7 with the answer already worked out.

1. **A one-line comment fix.** `training-kit/calibrate.py:265-267` says *"the 10.9x swing
   between 04:00 and 22:00"*. Against the file that script itself writes, max/min over
   `by_hour_calls` is **10.80** (9,102 calls at 22:00 against 843 at 05:00); read literally as
   04:00-vs-22:00 it is 10.75. Neither is 10.9. The published 10.8 in `PROJECT_STATUS.md` is
   correct — only the comment that appears to source it is wrong, so nothing published is
   affected. It is outside the optimizer, which is the only reason the correctness pass did
   not sweep it up.

2. **An accuracy change, deliberately untouched.** `step5_optimize.py:444` aggregates with
   `.groupby("zone_id")["rate_per_hour"].mean()`. Zones with no calls in an hour have no row,
   so the mean is taken over fewer hours and comes out high — which is why the run log reports
   a 3.7 calls/hour minimum where the data gives 3.575. `step6` does the same aggregation
   correctly with `fillna(0.0)`. Left alone on purpose: the correctness pass changed claims,
   not computed quantities.

### Known incomplete surfaces

- **The dashboard has no dispatch endpoint.** `DispatcherService` exists in the backend but
  was never wired to a route, so the page says so rather than showing a broken list.
  Everything else in it works. Its `docker compose up` path is unverified — Docker was never
  installed on the dev machine.
- **"🤖 Fine-tuned Gemma"** in the demo needs Google's gated `gemma-2b-it` base weights
  (~5 GB, Hugging Face account + licence). The button reports what is missing rather than
  pretending. **⚡ Quick** is the default and needs no model; the demo does not depend on this.
- Old Mac-era scripts in `call-agent/mtp1_eval/retune/` still carry absolute
  `/Users/prishakanodia/...` paths. They were already non-runnable here and are kept
  unchanged as a record of how training was done. Do not "fix" them.

---

## 5. Repo map

| Folder | What it is |
|---|---|
| `call-agent/` | **Agent 1.** Demo app, backend, launchers, eval harnesses (`mtp1_eval/`, `mtp2_eval/`), report, `Media/` |
| `coverage-optimizer/` | **Agent 3.** `step1…step8` build `build/` + `figures/` |
| `resource-allocation/` | **Agent 2.** Allocator, fine-tuned model, `DATA/`, `emergency-dashboard/` |
| `text-analyzer/` | Severity/text model training — notebooks, `Models/`, checkpoints (~4 GB) |
| `simulation/` | Standalone React city simulation, no backend needed |
| `voice-assistant/` | Voice assistant Colab notebook |
| `datasets/` | Raw FIR datasets (Bengaluru, Delhi North), `ambulance-2018.xlsx` |
| `docs/` | Slide decks, conference abstract, system spec, and `analysis-2026-07/` — the evidence trail |
| `training-kit/` | audit → prep → train → calibrate, with the leakage audit |

**Two duplicate-looking pairs that are intentional:**

- `call-agent/call_agent_system/` is the current backend; `call-agent/MTP2/call_agent_system/`
  is the original as-submitted snapshot. The only difference is the improved extraction prompt.
- The two `emergency-sim-full/` copies are **different apps**: `simulation/…` is the
  standalone frontend; `text-analyzer/emergency-sim-full/` has a `server.js` + `incident.py`
  backend.

`docs/analysis-2026-07/` is worth an hour of your time before you change anything. It holds
the scripts behind every claim, and — more usefully — the record of what was tried and
failed.


### What is NOT in this repository — about 1.5 GB, deliberately

`git clone` gives you the code and enough build artifacts to **start the demo**, but not the
data behind the numbers. This is intentional, and the most important line of `.gitignore` is
`datasets/`.

| Not shipped | Size | Why | Recoverable? |
|---|---|---|---|
| `datasets/` | 439 MB | **Identifiable personal and medical data** — see the warning below | **No — must be transferred** |
| `text-analyzer/Models/`, `text-analyzer/results/` | ~420 MB | training checkpoints | by retraining |
| `resource-allocation/gemma_psap_finetuned/` | 189 MB | the fine-tuned LoRA adapter | by retraining |
| `training-kit/build/` | 38 MB | `calibration.json`, the learned dispatch policies | by re-running the training kit **against the datasets** |
| `docs/analysis-2026-07/results/private/` | 200 KB | Agent 1 results with addresses not yet stripped | `scripts/sanitise_fir_results.py` |

**The demo still runs without any of it.** `coverage-optimizer/build/` *is* committed,
including `alloc_static.npy`, which the demo loads at startup — so a fresh clone opens and
works on a local model. What you cannot do without the datasets is **reproduce any of the
measured numbers**: the 154 Delhi FIRs, the 112 Bengaluru FIRs, the calibration behind the
3.97-minute bottleneck. `PROJECT_STATUS.md` cites `training-kit/calibrate.py` →
`build/calibration.json` for that headline figure, and that file is not in the clone.

**⚠ `datasets/ambulance-2018.xlsx` is identifiable medical data.** This is the most sensitive
file in the project and it deserves naming explicitly. Quoting
[`AMBULANCE_2018_FINDINGS.md`](docs/analysis-2026-07/AMBULANCE_2018_FINDINGS.md) §0: the
columns `Caller Number`, `Patient Name` and `Patient Address` are **populated**. It is real
identifiable medical data about real people, across 205,458 ambulance dispatches, and it has
**not** been de-identified — the project maintains `training-kit/C.Files.deidentified/` for
exactly this purpose and nothing equivalent was ever done for this file.

The FIR PDFs are the same class of problem: real police reports naming real victims, addresses
and accused persons. `docs/analysis-2026-07/results/private/` is excluded separately from the
datasets for the same reason, with `sanitise_fir_results.py` to strip addresses.

**Handling rules, and please keep them:** ask the previous maintainer for `datasets/` directly;
never commit any of it; check `.gitignore` before any commit that touches `datasets/`; never
include it in a ZIP handed to a third party; prefer the de-identified copies for anything you
publish. If you take one thing from this document, let it be that this data being on a laptop
is a much bigger liability than any API key ever was.

If you only want to run and demo the system, you do not need any of this. If you intend to
verify a claim or continue the measurement work, you need `datasets/` first, and that is the
gating dependency for the stand-down test in §4.

---

## 6. Traps you will otherwise hit

1. **The `gemma3:7b` alias lies.** Gemma 3 has no 7B variant — it ships 1B/4B/12B/27B.
   `gemma3:7b` is a *local alias* for whatever weights were pulled. This caused the single
   worst measurement error in the project: every number published before 27 July came from
   the **1B** while the docs said 7B. Fixing it moved end-to-end task success from 0.433 to
   0.667. Check what the tag actually points at with `ollama list` — 815 MB is the 1B,
   3.3 GB the 4B.

2. **Memory, not CPU, is the binding constraint.** The model needs ~3 GB; the dev machine
   has 7.4 GB total. The 154-report run must be started with other applications closed, and
   the practical floor is ~3.24 GB free. `run_fir_test.ps1` checks memory first and refuses
   with a list of what to close, because that is the failure that actually happened twice.
   Both failures aborted cleanly — the abort guard stops on repeated failures rather than
   writing them in as answers.

3. **Some documents still say `E:\PSAP\...`.** The project has lived on three drive letters.
   The analysis scripts were fixed to a `ROOT` prefix, but stray absolute paths remain in
   prose. Treat any `E:\` you see as "the repo root".

4. **The demo runs fully offline and should stay that way.** No accounts, no API keys, no
   cloud. The single exception is opt-in and clearly labelled: a `SARVAM_API_KEY` in `.env`
   makes a tickbox appear for Hinglish, and the screen states when call text is leaving the
   machine. Leave it unticked and nothing does. Please preserve that property — it is a
   large part of why this is presentable to a public agency.

5. **Test what you can only reach by speaking.** Building the live console surfaced eleven
   defects — among them a stabbing that dispatched no ambulance, and a spoken "two" that was
   discarded before anything could read it. No existing test caught any of them, because
   none could be reached by typing. On this system, the failures that matter were found by
   talking to it.

6. **Three columns in the dispatch log are all called "response time" and mean different
   things.** Get this wrong and you overstate the project's headline by 7×.

   | | What it actually is | Median | Filled |
   |---|---|---|---|
   | **A→B** | call answered → vehicle assigned — *the human processing gap* | **3.97 min** | 79.8% |
   | **B→C** | vehicle assigned → on scene — *the real response time* | **7.78 min** | **2.1%** |
   | **D→E** | DCR raised → local station arrives — ***not a response time at all*** | **58.23 min** | 95.9% |

   The trap is that the nearly-always-populated column is the one you least want. **3.97 min
   is the gap the agent removes, not how long help takes to arrive** — `baseline.py` says so
   in its own docstring and nothing in the codebase makes the mistake. Keep it that way. Also
   note B→C's mean is 23.88 and p90 is 63.88, so quote the median with the p90 beside it.
   The source spreadsheet's column *headings* are shifted relative to their contents, so
   never trust a heading name here.

7. **`R² = 0.958` is weaker evidence than it looks, and this is the project's sharpest
   methodological finding.** The optimizer's travel model is fitted by quantile matching,
   which sorts both series before regressing one on the other. On the ambulance data it
   returns **R² = 0.983** for a relationship whose true per-row correlation is **Pearson
   −0.0024** — i.e. none. The statistic *cannot distinguish a good model from no model*.

   This does not prove the police fit is wrong; police data cannot pair distance and time per
   incident, which is why quantile matching was used at all, so the model form remains untested
   in both directions. But do not cite that R² as evidence the model works, and do not let
   anyone else either.

8. **`resource-allocation/DATA/FIR_Dataset.xlsx` trains against the wrong target.** Its
   `Vehicles_Assigned` column mixes emergency vehicles (35 rows, 23%) with **the civilian
   vehicles that crashed** (65 rows, 42%) — ground truth for row 1 is *"Haryana Roadways Volvo
   Bus, HR-55Q-3911"*, the bus that hit the pedestrian. `benchmark_finetuned_fir.py` trains and
   scores against that column. The file was also machine-generated from the 154 Delhi FIRs, so
   its `Incident_Description` is a rewrite, not real report text. This is worse than a label
   leak: a leak inflates a score, this teaches the wrong question.

9. **The override log is synthetic and the docs lean on it.**
   `frontend/overrides/overrides.jsonl` is 199 rows with the **identical reason string** on
   every one, operator `unknown`, all escalated — generated test data. `PROJECT_STATUS.md`
   cites this mechanism as the route to full automation (Stage 2). The mechanism is real; the
   evidence in that file is not. Stage 2 needs real operator decisions, and this is not them.

---

## 7. If you read only one paragraph

The pipeline is complete and measured end-to-end on real Delhi operational data. The
bottleneck it attacks — a fixed ~4-minute human call-processing delay across 109,945 real
dispatches — is empirically proven, and the agent removes it at ~30 s/call on an ordinary
laptop. It is not merely a Delhi result: the call reader scores 96% on 154 real Delhi FIRs
in Hindi and 96% on 112 real Bengaluru FIRs in Kannada, the second from damaged PDFs in a
script nothing was tuned for. What remains is accuracy, not speed — 0.667 end-to-end today,
limited now by known benchmark-label flaws rather than by model size — and the route there
is real call audio and operator-logged decisions, not more rules. The stand-down question —
does it know when *not* to send an ambulance — has been asked and answered: the system failed
that test at 48/158, the gate was rebuilt so that only an explicit "nobody is hurt" withholds,
and the honest number went *down* to 11% because the original 30% was withholding on a signal
it had never earned. Earning it back needs the Bengaluru text layer fixed, not more rules. The
half-built work is road routing, where the console has real road distances and the optimizer
still does not. And the one genuinely open *question* is whether ambulance placement buys
response time at all — which the 2018 CATS data says it does not.
