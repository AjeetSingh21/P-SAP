# How to run this project

This repo contains one main runnable app — the **Call Agent demo** in `call-agent/` —
plus several supporting components that can be run on their own. Start with the demo;
everything else is optional.

---

## 1. The main demo — Call Agent (`call-agent/`)

A live 112/911 call demo: it listens to (or reads) an emergency call, extracts the
incident, decides what to dispatch, and picks which ambulance goes from which base.
Everything runs locally — no accounts, no API keys, no cloud.

### Easiest way (Windows, no coding)

Double-click:

```
call-agent\START_HERE.bat
```

- The **first** run installs everything (Python, Ollama, the local AI model, all
  packages). It takes **10–20 minutes** and needs internet. Later runs start in seconds.
- A black window appears — that's normal, the app runs inside it. **Keep it open.**
- A browser tab opens by itself at **http://localhost:8501** when it's ready.
- If Windows shows a blue **"Windows protected your PC"** box, click
  **More info → Run anyway**.

**To stop:** close the black window. **To run again:** double-click `START_HERE.bat` again.

Full beginner walkthrough (including a one-line terminal install): [call-agent/WINDOWS_SETUP.md](call-agent/WINDOWS_SETUP.md)
Mac/Linux: run `call-agent/run.sh` — details in [call-agent/MAC_SETUP.md](call-agent/MAC_SETUP.md)

### Manual way (if everything is already installed)

Two terminals:

**Terminal 1 — start the local model** (the app needs it running):

```
ollama serve
```

**Terminal 2 — start the app:**

```
cd call-agent
.venv\Scripts\python.exe -m streamlit run frontend\streamlit_app.py
```

> **Important:** always use the project's Python (`call-agent\.venv\Scripts\python.exe`),
> not plain `python`. Whisper (the speech recogniser) is installed only inside the
> project's virtual environment.

The app opens at http://localhost:8501. A guided demo walkthrough is in
[call-agent/DEMO_SCRIPT.md](call-agent/DEMO_SCRIPT.md).

### Running the tests

All test commands, what each one proves, and expected results are in
[call-agent/RUNBOOK.md](call-agent/RUNBOOK.md). The short version (Ollama must be running):

```
cd call-agent\mtp2_eval
..\.venv\Scripts\python.exe pipeline_test.py   # full chain, voice in -> ambulance out (~4 min, expect 8/8)
..\.venv\Scripts\python.exe stress_test.py     # 28 hostile cases (~10 s, expect 28/28)
..\.venv\Scripts\python.exe cue_safety.py      # 5,000 ASR-degraded transcripts (~3 min, expect PASS)
..\.venv\Scripts\python.exe e2e_live.py        # accuracy on 30 calls (~11 min)
```

---

## 2. Coverage Optimizer (`coverage-optimizer/`)

Positions the ambulance fleet so the 30-minute emergency chain closes for 95% of
demand. Not needed for the demo (the demo reads its pre-built artifacts from
`coverage-optimizer/build/`), but the pipeline can be re-run step by step:

```
cd coverage-optimizer
python step1_build_demand.py
python step2_fetch_hospitals.py
python step3_traveltime.py
python step4_coverage_map.py      # headline result
python step5_optimize.py
python step6_why_relocation_fails.py
```

Each step writes to `build/` and `figures/` and prints what it found. See
[coverage-optimizer/README.md](coverage-optimizer/README.md) for solver notes
(CBC vs HiGHS) and the model behind it.

---

## 3. City simulation (`simulation/emergency-sim-full/`)

A standalone React city simulation — frontend only, no backend needed.
Requires [Node.js](https://nodejs.org).

```
cd simulation\emergency-sim-full
npm install
npm run dev
```

Vite prints a local URL (usually http://localhost:5173) — open it in a browser.

---

## 4. Emergency dashboard (`resource-allocation/emergency-dashboard/`)

A FastAPI + React dashboard for tracking calls and dispatches, part of the MTP-1
resource-allocation work. It has its own Docker setup:

```
cd resource-allocation\emergency-dashboard
docker-compose up
```

See [resource-allocation/emergency-dashboard/README.md](resource-allocation/emergency-dashboard/README.md)
for the non-Docker setup.

---

## 5. Training kit (`training-kit/`)

For training a dispatch model on your own data (the data never leaves your machine):

```
cd training-kit
pip install -r requirements.txt
# edit config.py — point DATA_PATH at your file, map your column names
python audit.py     # do not skip this
python prep.py
python train.py
```

Why the audit step is mandatory is explained in [training-kit/README.md](training-kit/README.md).

---

## Troubleshooting (the demo)

| Problem | Fix |
|---|---|
| Blue "Windows protected your PC" box | **More info → Run anyway** |
| "winget is missing" | Install **App Installer** from the Microsoft Store, re-run `START_HERE.bat` |
| Python not found right after installing | Close the window, double-click `START_HERE.bat` once more |
| Browser didn't open | Go to http://localhost:8501 manually |
| Nothing at that address / "Live" greyed out | Make sure the black window is still open and setup finished; check Ollama is running |
| Whisper errors / "no module named whisper" | You ran the wrong Python — use `call-agent\.venv\Scripts\python.exe` |

More detail: [call-agent/WINDOWS_SETUP.md](call-agent/WINDOWS_SETUP.md) and
[call-agent/RUNBOOK.md](call-agent/RUNBOOK.md).
