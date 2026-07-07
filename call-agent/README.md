# PSAP Call Agent

An AI emergency (112/911) call-taker + dispatcher. It listens to a call
(**ASR → LLM → TTS**), extracts a structured incident, and recommends what to
dispatch — end to end, in one screen.

## Run the app (one command)

```bash
./run.sh
```

First run creates a virtualenv and installs the three frontend dependencies,
then opens the app at **http://localhost:8501**.

Or manually:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install streamlit pandas altair
.venv/bin/python -m streamlit run frontend/streamlit_app.py
```

## What you'll see — a single guided page

1. **Configure & run a call** — pick the ASR + LLM + TTS engines and a sample
   112/911 call, then press **Run call**.
2. **What the agent understood** — the conversation plus the structured incident
   it extracted (checked against ground truth).
3. **Recommended dispatch** — units to send (🚑 ambulance / 🚓 PCR / 🚒 fire).

Plus an expander with the full **80-combination evaluation study**.

## Optional extras

- **Real-LLM mode** (under *Advanced options*) runs the actual model for the
  extraction — needs an API key in `.env` (`GEMINI_API_KEY` / `OPENAI_API_KEY`).
- **Fine-tuned Gemma dispatch** (the MTP-1 thesis model, loaded locally) —
  `pip install -r frontend/requirements-finetuned.txt`.
- **Gemini allocator service** — `python frontend/run_allocator_server.py`.

## Project layout

| Path | What it is |
|---|---|
| `frontend/streamlit_app.py` | the single-page app (this UI) |
| `call_agent_system/` | MTP-2 Call Agent backend (ASR × LLM × TTS), unchanged |
| `../resource-allocation/` | MTP-1 resource-allocation backend + fine-tuned model |
| `mtp1_eval/`, `mtp2_eval/` | evaluation scripts + reports |
| `results/` (in `call_agent_system/`) | the real 80-combination study |

The backends are used **as-is** — the frontend never modifies them.
