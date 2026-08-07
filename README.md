# PSAP — AI Emergency Response System

One unified project. Two AI agents and an optimizer:

1. **Call Agent (MTP-2)** — answers a 112/911 call: ASR → LLM → TTS, extracts a
   structured incident, checks it against ground truth.
2. **Resource Allocation Agent (MTP-1)** — decides what to dispatch
   (ambulance / PCR / fire engine). In the demo this is a **deterministic table** whose
   counts were learned from 329,756 real Delhi dispatches, not a model. A fine-tuned Gemma
   is also wired in as an alternative, but it is not the default and not what the numbers
   below measure.
3. **Coverage Optimizer** — decides *which* ambulance goes, from *which* base, and
   whether the whole 30-minute chain (base → scene → hospital) still closes.

The split is deliberate: **the language model never picks the ambulance.** It reads
the call and says an ambulance is needed; the optimizer — which knows where the
fleet is parked and how long every base takes to reach every zone — says which one
goes. An LLM has no basis for choosing a vehicle, and a solver has no basis for
reading a transcript.

Everything runs **locally on your computer** — no accounts, no API keys, no cloud.
The one exception is opt-in and clearly marked: if you put a `SARVAM_API_KEY` in `.env`,
a tickbox appears offering Sarvam AI for Hinglish calls. Leave it unticked and nothing
leaves the machine. Tick it and the screen tells you the call text is being sent out.

---

## 🚀 Run it on your computer

> 🆕 **Brand new computer, nothing installed?** Start with
> **[`SETUP_ON_A_NEW_COMPUTER.md`](SETUP_ON_A_NEW_COMPUTER.md)**. It is written for someone
> with no Python, no Node, no Ollama and no Git: how to get a copy while the repo is
> private, the one command that installs everything, the live call console on port 8600,
> what the machine actually needs, and the two things (microphone permission and a Hindi
> voice) you have to do by hand.

> **Getting a copy.** This repository is **private**, so the download links below only
> work for accounts that have been given access — to anyone else GitHub returns a 404.
> If you are sharing this with someone, either add them as a collaborator, or send them
> a ZIP of the folder directly (right-click the `PSAP` folder → **Send to → Compressed
> folder**). Making the repo public would fix the links — but see the two credential
> notes below before doing it.

> **Before publishing: two credentials, and they need opposite things.**
>
> **1. Two Google (Gemini) API keys ARE in the git history**, across 69 commits. The
> working tree is clean — all three files carry `YOUR_GEMINI_API_KEY` placeholders — but
> history is not, and anyone who can clone can recover them. **They must be revoked before
> the repository is made public, not after.** Rewriting history does not help: every
> existing clone keeps them, and GitHub retains unreferenced objects. Which keys, which
> files, and who can revoke them: [`SECURITY_KEYS_TO_REVOKE.md`](SECURITY_KEYS_TO_REVOKE.md).
>
> **2. A Google service-account key sits in the working tree** — `resource-allocation/`,
> matching the `social-media-aut-*.json` rule in `.gitignore`. It is a **live credential
> with a real private key**, and it has **never been committed**. Publishing the repository
> does not expose it; the thing protecting it is one `.gitignore` line, so what it needs is
> to be **rotated and moved out of the working tree**, not scrubbed from anywhere. Verified
> two ways: no commit contains the file under any name, and no commit anywhere in the
> repository contains a private-key payload line.
>
> *This block previously read "do not [publish] until the Google service-account key in
> `resource-allocation/` has been rotated and **scrubbed from the git history** — publishing
> exposes it permanently." Both halves were wrong about which credential is which. The
> service-account key is not in the history, so scrubbing it is a task that cannot be done
> and publishing does not expose it. The keys that publishing genuinely does expose are the
> two Gemini keys, which that sentence did not mention. The correction matters because the
> old wording pointed the reader at the safe credential and away from the dangerous one.*

### Windows (easiest — no coding at all)

1. **Get the project folder** onto the machine (see the note above — a ZIP is fine;
   from GitHub it is the green **`< > Code`** button → **Download ZIP** → right-click →
   **Extract All**).
2. **Open the folder.**
3. **Double-click `call-agent\START_HERE.bat`.** That's it.

What to expect:

- The **first** run installs everything it needs (Python, Ollama, the local AI
  model, all packages). It takes **10–20 minutes** and needs internet.
  Later runs start in seconds.
- A **black window** appears — that's normal, the app is running inside it.
  **Keep it open.**
- A **browser tab opens by itself** at `http://localhost:8501` when it's ready.
- If Windows shows a blue **"Windows protected your PC"** box, click
  **More info → Run anyway** (it appears only because the file came from the internet).

**To stop:** close the black window. **To run again later:** double-click
`START_HERE.bat` again (it'll be quick).

Prefer a terminal? With the folder already on the machine, this does the setup and
launch without the double-click:

```powershell
powershell -ExecutionPolicy Bypass -File call-agent\bootstrap.ps1
```

(`call-agent\install.ps1` is the download-and-install version, meant to be fetched over
the web with `irm … | iex`. It cannot work while the repository is private — the raw URL
returns 404 — so it is kept for the day the repo is published, not for use today.)

### Mac / Linux

Open Terminal and paste these blocks one at a time.

**1. Install Ollama** (the local-model runner) — on a Mac with
[Homebrew](https://brew.sh):

```bash
brew install ollama
```

**2. Get the project and the model.** The `git clone` line needs access to the private
repo (see the note above); with a ZIP, just `cd` into the extracted folder instead.

```bash
git clone https://github.com/AjeetSingh21/PSAP.git
cd PSAP
ollama serve &                     # start the model runner in the background
ollama pull gemma3:4b              # ~3.3 GB; the Windows installer pulls this one too
ollama cp gemma3:4b gemma3:7b      # the code asks for this tag — this makes it resolve
```

`gemma3:1b` works as well and is a much smaller download (~815 MB) if the machine is
short on memory — alias it the same way. The app reads the size back from Ollama and
names whichever one is actually loaded, so the screen never claims the wrong model.
Check which one the tag points at with `ollama list`: 815 MB is the 1B, 3.3 GB the 4B.

> Gemma 3 has **no 7B variant** — it ships as 1B / 4B / 12B / 27B. `gemma3:7b` is a local
> alias for whichever weights you pulled, and `gemma3_7b` in the code is an identifier,
> not a size claim. Note that the local-model numbers in the reports were measured on the
> **1B**; the 4B will not reproduce them exactly and should score higher.

**3. Run the app:**

```bash
call-agent/run.sh
```

The first run creates a Python environment and installs the packages, then the
app opens at `http://localhost:8501`.

### What you'll see

A live 112/911 call demo: pick a sample call (or type/speak your own), press
**Run call**, and watch it step by step — what the system *heard* → what it
*understood* → what it *dispatches* → **which ambulance, from which base, to
which hospital** → what the hospital is told before the ambulance arrives.

A guided 5-minute walkthrough is in [`call-agent/DEMO_SCRIPT.md`](call-agent/DEMO_SCRIPT.md).

### The tests (live, nothing mocked)

Every claim in the reports can be re-run on your machine. With Ollama running, one
command runs the lot and prints a pass/fail summary:

```
call-agent\.venv\Scripts\python.exe call-agent\run_tests.py
```

Add `--full` to also score 30 calls for accuracy (~11 min more). Individual commands,
and what each one proves, are in [`call-agent/RUNBOOK.md`](call-agent/RUNBOOK.md).

| Test | What it does | Expect |
|---|---|---|
| `pipeline_test.py` | voice in → ambulance out, 8 scenarios, real speech through real Whisper | 8/8 pass (~3 min) |
| `stress_test.py` | 28 hostile cases — garbage input, contradictions, Hindi, "nobody is hurt" | 28/28 pass (~5 s) |
| `cue_safety.py` | 5,000 ASR-degraded transcripts scanned for dangerous cue collisions | PASS (~6 min) |
| `e2e_live.py` | full accuracy scoring on 30 calls against ground truth | report (~11 min) |

The first three are gates — they fail the run. The fourth is a measurement with no
pass mark: a 1B model moves a point or two between runs, so it reports rather than
judges.

More detail: [`HOW_TO_RUN.md`](HOW_TO_RUN.md) covers every runnable component in
the repo (optimizer pipeline, city simulation, dashboard, training kit), and
[`call-agent/WINDOWS_SETUP.md`](call-agent/WINDOWS_SETUP.md) has Windows
troubleshooting.

---

## Folder guide

| Folder | What it is | Came from |
|---|---|---|
| `call-agent/` | **MTP-2 Call Agent** — Streamlit demo app, ASR×LLM×TTS backend, launchers, eval scripts + reports (`mtp1_eval/`, `mtp2_eval/`), `MTP2_Report.pdf`, `Media/` (demo video, validation docs) | `psap/` |
| `coverage-optimizer/` | **Ambulance coverage optimizer** — positions the fleet so the 30-min chain closes for 95% of demand. `step1…step6` build `build/` + `figures/`; the demo reads those artifacts through `call-agent/frontend/fleet_dispatcher.py` | new |
| `resource-allocation/` | **MTP-1 allocator** — `Agent_allocator.PY`, `Predict.py`, fine-tuned `gemma_psap_finetuned/` model, `DATA/` (cleaned FIR dataset), `emergency-dashboard/` (FastAPI + React, both runnable) | `PSAP II/PSAP/` |
| `text-analyzer/` | Severity/text model training — notebooks, `Models/`, training checkpoints in `results/` (~4 GB), plus its own wired copy of `emergency-sim-full/` (socket.io backend version) | `PSAP II/Text Analyzer/` |
| `voice-assistant/` | Voice assistant Colab notebook | `PSAP II/Voice Assistant/` |
| `simulation/` | Standalone React city simulation (`emergency-sim-full/`, no backend needed) | `PSAP II/emergency-sim-full/` |
| `datasets/` | Raw FIR datasets: `FIR dataset/` (Bengaluru), `FIR_delhi_north/` (+ student annotations), `Firs/`, `accident_details_1.xlsx`, `Untitled0.ipynb` (FIR→Excel extraction notebook) | `PSAP II/` |
| `docs/` | `PSAP_Project_Overview.pptx`, `Towards-Autonomous-Emergency-Response.pptx`, conference abstract, system specification | `psap/` + `PSAP II/` |

*(Formerly two separate folders — `psap` and `PSAP II` — merged and reorganized
on 2026-07-05. Nothing was deleted; everything was relocated as mapped above.)*

## Known limits

- **"🤖 Fine-tuned Gemma"** in the demo's dispatch section needs Google's
  `gemma-2b-it` base weights under the LoRA adapter. That is a gated ~5 GB download
  needing a Hugging Face account and Google's licence, so the button reports what is
  missing rather than pretending to be ready. **⚡ Quick** needs no model at all and is
  the default — the demo does not depend on this button.
- **The dashboard has no dispatch endpoint.** `DispatcherService` exists in the backend
  but was never wired to a route, so that page says so instead of showing a broken list.
  Everything else in it — logging a call, listing, detail, update, delete — works; see
  [`HOW_TO_RUN.md`](HOW_TO_RUN.md#4-emergency-dashboard-resource-allocationemergency-dashboard).
  Its `docker compose up` path is unverified because Docker is not installed here.
- **The accuracy numbers come from a synthetic benchmark**, not real 112 calls, and
  three of that benchmark's labels are broken in ways documented in
  [`call-agent/RUNBOOK.md`](call-agent/RUNBOOK.md). Real call audio and real ambulance
  logs are the next piece of work, and they need data, not code.

## Notes on duplicates (intentional, kept on purpose)

- `call-agent/call_agent_system/` is the **current improved** backend;
  `call-agent/MTP2/call_agent_system/` (+ `MTP2.zip`) is the **original as-submitted
  snapshot** — the only difference is the improved extraction prompt.
- The two `emergency-sim-full` copies are **different apps**: `simulation/…` is the
  standalone frontend demo; `text-analyzer/emergency-sim-full/` is the fuller
  version with `server.js` + `incident.py` backend.

## Path changes made during the merge

Code that pointed at the sibling folder `PSAP II/PSAP/` now points at
`resource-allocation/` (7 files patched, all verified):
`frontend/local_allocator.py`, `frontend/run_allocator_server.py`,
`frontend/allocator_client.py`, `frontend/streamlit_app.py`,
`mtp1_eval/benchmark.py`, `mtp1_eval/benchmark_finetuned.py`,
`mtp1_eval/benchmark_finetuned_fir.py` (+ the table in `call-agent/README.md`).

Old Mac-era scripts in `call-agent/mtp1_eval/retune/` still contain absolute
`/Users/prishakanodia/...` paths — they were already non-runnable on this machine
and are kept unchanged as a historical record of how training was done.
