# PSAP Call Agent — Frontend (Deploy Guide)

A Streamlit web app that showcases the MTP-2 Call Agent backend. Four pages:

- **🎧 Live Call Demo** — pick an ASR + LLM + TTS combo, a **seed**, and a sample
  emergency call, run it through the *real* backend, and watch it produce a
  structured incident record (scored vs ground truth, with a latency breakdown).
  Toggle **Simulated** (no keys) or **Real LLM** (calls the actual model API).
  A **stability check** runs the call across 3 seeds and clean-vs-noisy to show
  per-call **Robustness** and **Consistency**.
- **🧪 Run Evaluation** — run a fresh evaluation (`evaluate.py`) over any set of
  combinations / calls / seeds you choose, with a live progress bar, ranked
  results, and a CSV download.
- **🚑 Resource Allocation** — completes the pipeline: it sends the current
  call's transcript to the **MTP-1 Resource Allocation Agent**
  (`PSAP II/PSAP/Agent_allocator.PY`) and shows the units it recommends
  dispatching (location, incident type, ambulance, PCR, fire engine). The
  allocator runs as its own service and is called over HTTP — see section C.
- **📊 Results Dashboard** — the real study of all 80 backend combinations:
  leaderboard, latency-vs-accuracy trade-off, per-component and per-field charts.

By default everything runs in **simulated mode**, so **no API keys are required**
to run or deploy. (Real LLM mode is optional — see below.)

---

## A. Run it on your own computer first (1 minute)

Open a terminal in the project root (`PSAP/`) and run:

```bash
pip install -r frontend/requirements.txt
streamlit run frontend/streamlit_app.py
```

Your browser opens at **http://localhost:8501**. That's the whole app.

> If `streamlit` isn't found, use `python -m streamlit run frontend/streamlit_app.py`.

---

## B. Put it online and get a shareable link (free)

We'll use **Streamlit Community Cloud** — free, and it gives you a public URL
like `https://your-app.streamlit.app` to send your mentor.

### Step 1 — Put the code on GitHub
1. Create a free account at https://github.com if you don't have one.
2. Create a new **empty** repository (e.g. `psap-call-agent`). Don't add a README.
3. In a terminal in the `PSAP/` folder, run (replace the URL with yours):

   ```bash
   git add -A
   git commit -m "Add Streamlit frontend"
   git branch -M main
   git remote add origin https://github.com/<your-username>/psap-call-agent.git
   git push -u origin main
   ```

   > Your `.env` file (API keys) is already in `.gitignore`, so it will **not**
   > be uploaded. Good.

### Step 2 — Deploy on Streamlit Community Cloud
1. Go to https://share.streamlit.io and **sign in with GitHub**.
2. Click **"Create app"** → **"Deploy a public app from GitHub"**.
3. Fill in:
   - **Repository:** `<your-username>/psap-call-agent`
   - **Branch:** `main`
   - **Main file path:** `frontend/streamlit_app.py`
4. Click **Deploy**. First build takes ~2–3 minutes.
5. You'll get a URL like `https://psap-call-agent.streamlit.app` — **that's the
   link to share with your mentor.** 🎉

### Step 3 — Updating it later
Any time you change the code, just push again — the live app auto-updates:

```bash
git add -A && git commit -m "update" && git push
```

---

## C. Optional: the MTP-1 Resource Allocation page

The **🚑 Resource Allocation** page connects the *second* thesis backend — the
**Resource Allocation Agent (MTP-1)** in `../PSAP II/PSAP/Agent_allocator.PY` — to
the frontend. That backend is a small FastAPI service; the frontend just calls it
over HTTP. **No MTP-1 or MTP-2 file is modified.**

To use the page:

1. Make sure the allocator's dependencies are installed (once):
   ```bash
   pip install -r frontend/requirements-allocator.txt
   ```
2. Start the allocator service (leave this terminal open):
   ```bash
   python frontend/run_allocator_server.py
   ```
   It reads `GEMINI_API_KEY` from the repo-root `.env` (i.e. `PSAP/.env`, beside
   this repo's `README.md`), starts the existing `Agent_allocator.PY` unchanged on
   **http://127.0.0.1:8000**, and keeps the allocator folder as its working
   directory so its credential path resolves. If the key is missing it says so on
   startup and tells you which file to put it in.
   *(Or just press "🔌 Start the allocator server for me" on the page.)*
3. In the app: run a call on **🎧 Live Call Demo**, then open **🚑 Resource
   Allocation** and press **Allocate resources**. The dispatch decision comes
   straight from the MTP-1 backend.

> The allocator uses **Gemini** (`gemini-2.5-flash`). The fine-tuned Gemma model
> (`Predict.py`) is *not* used here — it needs a CUDA GPU + the gated base model,
> so it can only run in a GPU environment, not in this local app.
>
> This page needs the local allocator service, so it works when you run the app on
> your own machine. On Streamlit Community Cloud (a single web process) the
> service isn't running, so the page will show "allocator not reachable" there —
> the other three pages work on Cloud exactly as before.

---

## How it fits together (nothing in the backend was changed)

```
PSAP/
├── call_agent_system/        ← your backend, untouched
│   ├── call_agent/  data/  evaluation/  results/
├── frontend/                 ← this app (new)
│   ├── streamlit_app.py         the web app
│   ├── allocator_client.py      HTTP client for the MTP-1 allocator (stdlib only)
│   ├── run_allocator_server.py  starts Agent_allocator.PY unchanged (see section C)
│   ├── demo_dataset.json        500 sample calls for the live demo
│   ├── build_demo_dataset.py    regenerates demo_dataset.json from Media/Responses.json
│   ├── requirements.txt         streamlit + pandas
│   ├── requirements-real.txt    OPTIONAL deps for Real LLM mode
│   ├── requirements-allocator.txt  OPTIONAL deps for the MTP-1 allocator service
│   └── .streamlit/config.toml   theme
└── requirements.txt          ← same minimal deps (backup for the deploy)

(the MTP-1 allocator backend lives beside this repo, in ../PSAP II/PSAP/, and is
left untouched — the frontend only talks to it over HTTP)
```

The app adds `call_agent_system/` to its import path and calls the real
`CallAgent`, `load_dataset`, and `score_call` — so what you see in the demo is
the actual pipeline, not a mock-up. The dashboard reads the real result files in
`call_agent_system/results/`. The Resource Allocation page calls the real MTP-1
`Agent_allocator.PY` service over HTTP.

**Notes**
- The live-demo dataset (`demo_dataset.json`) is illustrative sample data built
  from `Media/Responses.json`, enriched to the full 7-field schema so the demo
  looks complete. The **dashboard numbers are the real MTP-2 results.**

---

## Optional: enabling "Real LLM" mode

By default the app is simulated and needs no keys. To make the **Real LLM** toggle
in the Live Demo actually call a model:

1. Install the optional packages:
   ```bash
   pip install -r frontend/requirements-real.txt
   ```
2. Provide an API key:
   - **Locally:** put it in the repo-root `.env` file (already git-ignored) as
     `GEMINI_API_KEY=your_key_here`. The app auto-loads it. Free keys come from
     [Google AI Studio](https://aistudio.google.com/apikey). The `.env` is **not**
     committed, so a fresh clone starts with no keys at all — every one you want
     has to be added by hand.
   - **On Streamlit Cloud:** add it under **App → Settings → Secrets**, e.g.
     `GEMINI_API_KEY = "..."`. (Also add the package to `requirements.txt` there.)
3. Per engine in real mode:
   - **Gemini Flash 2.5** → `google-generativeai` + `GEMINI_API_KEY`
   - **GPT-4o** → `openai` + `OPENAI_API_KEY`
   - **Gemma / Llama / Mistral** → a local **Ollama** server (e.g. `ollama run gemma3:7b`;
     see the repo `README.md` for the `gemma3:7b` alias — Gemma 3 has no real 7B build)

   None of these ship with a key. Whoever runs the app supplies their own.

Real ASR needs real audio, so real mode applies to the **LLM** (dispatcher replies
+ extraction); ASR/TTS stay simulated because the sample calls are text transcripts.
If a key or package is missing, the app tells you exactly what's needed instead of
crashing.
