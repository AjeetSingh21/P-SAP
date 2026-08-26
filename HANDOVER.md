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

Four harnesses; the first three are gates, the fourth reports without a pass mark (a small
model moves a point or two between runs, so judging it would be false precision).

| Test | Proves | Expect |
|---|---|---|
| `pipeline_test.py` | voice in → ambulance out, real speech through real Whisper | 8/8 (~3 min) |
| `stress_test.py` | 28 hostile cases: garbage, contradictions, Hindi, "nobody is hurt" | 28/28 (~5 s) |
| `cue_safety.py` | 5,000 ASR-degraded transcripts, dangerous cue collisions | PASS (~6 min) |
| `e2e_live.py` | accuracy against ground truth, 30 calls | report (~11 min) |

---

## 4. What is left

### The one piece of actual work

**Test the 167 no-injury Bengaluru records — does the agent correctly *decline* to call
them emergencies?** (~4 hours.)

Every measurement in this project asks the same question — *does it recognise a real
emergency?* — and answers it well. **None asks the opposite one: does it know when to stand
down?** A system that calls everything an emergency scores full marks on every test in this
repo and is useless in a control room. Those 167 records are the only data on hand that can
answer it. `run_standdown_test.ps1` is the runner.

### Blocked on data, not code — do not try to solve these by writing more rules

1. **Real 112 caller audio.** None exists here. Two narrower gaps hide inside this one and
   are easy to miss:
   - **Spoken Hindi has never been transcribed by this system.** Every Hindi result in
     these documents was driven from *text*. There is no Hindi voice on the dev machine to
     synthesise test audio with. How well Whisper hears Hindi is an open question, not a
     measured one.
   - **The browser microphone layer is unexercised.** `getUserMedia`, the silence detection
     that ends an utterance, and barge-in all need a human to grant mic permission.
     Everything downstream of the microphone is proven on real audio; the capture in front
     of it is not.

2. **The optimizer's core premise is refuted by the only real ambulance outcome data in the
   project.** `datasets/ambulance-2018.xlsx` (real Delhi CATS runs) shows ambulances are not
   based at police stations, are not based anywhere fixed (median run starts 9.57 km from
   the vehicle's own centre of operations), and their response time **does not vary with
   distance** — Pearson −0.0077, flat at ~16 min from 0.5 km to 100 km. The optimizer
   assumes placement buys response time. That assumption is currently unsupported.
   Read [`docs/analysis-2026-07/AMBULANCE_2018_FINDINGS.md`](docs/analysis-2026-07/AMBULANCE_2018_FINDINGS.md)
   before doing any further optimizer work. This is the most important open question in the
   project and it is an honest negative result, not a bug.

3. **Full automation (Stage 2) is not earned.** It needs months of logged operator agreement
   in a real control room. The mechanism is built; the data is not.

4. **Extraction accuracy ceiling.** Currently limited by *benchmark-label flaws*, not model
   size — of the 4 type errors in the latest 30-call run, 3 are cases where the generated
   ground truth labels an injury narrative `accident` with no collision mentioned. The
   agent's `medical` answer is the better real-world reading and is deliberately not
   "fixed". Similarly, of the 6 Delhi FIRs still typed wrongly, 5 contain no collision
   language at all — their `accident` label comes from the legal section filed afterwards,
   which the agent never sees. **The realistic ceiling on that test is ~147/154, and the
   measured 148 already sits at it.** Do not chase 154/154; you would be fitting to broken
   labels.

   Sarvam AI was tested and is **not** needed — the 4B handles Hinglish adequately (17/20),
   and Sarvam's models are either far too large for this hardware or need training it cannot do.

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
| `datasets/` | 439 MB | **Real FIR PDFs with street addresses and personal details of real people**, plus the Delhi dispatch logs and `ambulance-2018.xlsx` | **No — must be transferred** |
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

**Getting the data, and handling it.** Ask the previous maintainer for `datasets/` directly —
it is not on GitHub and never should be. Treat it as personal data, because that is what it
is: real police reports naming real victims, addresses and accused persons. It is why the
repository is structured with a `C.Files.deidentified` folder and a sanitiser script, and why
the address-bearing result files are excluded separately from the datasets themselves. Do not
commit any of it, do not put it in a public bucket, and prefer the de-identified copies for
anything you intend to publish or share.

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

---

## 7. If you read only one paragraph

The pipeline is complete and measured end-to-end on real Delhi operational data. The
bottleneck it attacks — a fixed ~4-minute human call-processing delay across 109,945 real
dispatches — is empirically proven, and the agent removes it at ~30 s/call on an ordinary
laptop. It is not merely a Delhi result: the call reader scores 96% on 154 real Delhi FIRs
in Hindi and 96% on 112 real Bengaluru FIRs in Kannada, the second from damaged PDFs in a
script nothing was tuned for. What remains is accuracy, not speed — 0.667 end-to-end today,
limited now by known benchmark-label flaws rather than by model size — and the route there
is real call audio and operator-logged decisions, not more rules. The one genuinely open
piece of work is the stand-down test: proving the system knows when *not* to send an
ambulance. The one genuinely open question is whether ambulance placement buys response
time at all, which the 2018 CATS data says it does not.
