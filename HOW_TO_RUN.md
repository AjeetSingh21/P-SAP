# How to run this project

> 🆕 **On a brand new computer with nothing installed?** Read
> **[`SETUP_ON_A_NEW_COMPUTER.md`](SETUP_ON_A_NEW_COMPUTER.md)** first. It covers getting a
> copy while the repository is private (a plain `git clone` fails), installing Git and
> `winget` on a bare machine, the **live call console on port 8600**, how much RAM this
> really needs, and the microphone permission and Hindi voice you have to set up by hand.
> This page assumes you already have the folder on the machine.

## One command installs everything

From the repository root. This installs Python 3.11, the virtualenv, every Python
dependency, Ollama, the local AI model, Node.js and the npm packages — then starts the
Call Agent demo.

**Windows**

```
powershell -ExecutionPolicy Bypass -File setup.ps1
```

**macOS / Linux**

```
bash setup.sh
```

**Windows, without a terminal:** double-click `START_HERE.bat` in the project root.

- The **first** run takes **10–20 minutes** and needs internet — it's downloading the
  tools and the ~3.3 GB local model. Later runs start in seconds.
- A browser tab opens by itself at **http://localhost:8501** when it's ready. Keep the
  terminal (or black window) open — the app runs inside it.
- If Windows shows a blue **"Windows protected your PC"** box, click
  **More info → Run anyway**.
- Re-running is safe: every step checks first and skips whatever is already installed.

Flags: `-DemoOnly` / `--demo-only` installs just the Call Agent demo and skips the Node
and side components. `-NoLaunch` / `--no-launch` installs without starting the app.

> **Copied this folder from another machine?** Delete `call-agent/.venv` first, or just
> run the installer — it detects a virtualenv whose base interpreter belongs to a
> different computer (the `No Python at '...'` error) and rebuilds it automatically.

---

## 1. The main demo — Call Agent (`call-agent/`)

A live 112/911 call demo: it listens to (or reads) an emergency call, extracts the
incident, decides what to dispatch, and picks which ambulance goes from which base.
Everything runs locally — no accounts, no API keys, no cloud.

The one command above already sets this up and launches it. The sections below are for
running the pieces by hand.

Full beginner walkthrough: [call-agent/WINDOWS_SETUP.md](call-agent/WINDOWS_SETUP.md) ·
Mac/Linux notes: [call-agent/MAC_SETUP.md](call-agent/MAC_SETUP.md)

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

One command runs them all in order and prints a pass/fail summary (Ollama must be
running — the script checks and tells you if it isn't):

```
call-agent\.venv\Scripts\python.exe call-agent\run_tests.py
```

Add `--full` to also score 30 calls for accuracy (~11 min more).

To run them one at a time instead — what each proves and the expected result is in
[call-agent/RUNBOOK.md](call-agent/RUNBOOK.md):

```
cd call-agent\mtp2_eval
..\.venv\Scripts\python.exe pipeline_test.py   # full chain, voice in -> ambulance out (~3 min, expect 8/8)
..\.venv\Scripts\python.exe stress_test.py     # 28 hostile cases (~5 s, expect 28/28)
..\.venv\Scripts\python.exe cue_safety.py      # 5,000 ASR-degraded transcripts (~6 min, expect PASS)
..\.venv\Scripts\python.exe e2e_live.py        # accuracy on 30 calls (~11 min)
```

---

## 2. Coverage Optimizer (`coverage-optimizer/`)

Positions the ambulance fleet so the 30-minute emergency chain closes for 95% of
demand. Not needed for the demo (the demo reads its pre-built artifacts from
`coverage-optimizer/build/`), but the pipeline can be re-run step by step:

The installer already put these dependencies in the project virtualenv, so use its
Python (`call-agent\.venv\Scripts\python.exe`, or `call-agent/.venv/bin/python` on
Mac/Linux):

```
cd coverage-optimizer
..\call-agent\.venv\Scripts\python.exe step1_build_demand.py
..\call-agent\.venv\Scripts\python.exe step2_fetch_hospitals.py
..\call-agent\.venv\Scripts\python.exe step3_traveltime.py
..\call-agent\.venv\Scripts\python.exe step4_coverage_map.py      REM headline result
..\call-agent\.venv\Scripts\python.exe step5_optimize.py
..\call-agent\.venv\Scripts\python.exe step6_why_relocation_fails.py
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

A FastAPI service for logging calls and dispatches, part of the MTP-1 resource-allocation
work. Run the backend on its own — no Docker needed:

```
cd resource-allocation\emergency-dashboard\backend
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m uvicorn app.main:app --port 8000
```

Port 8000 is what the React frontend expects by default — keep it unless you also set
`REACT_APP_API_URL`. Then open http://127.0.0.1:8000/docs for the interactive API page, or:

```
curl -X POST http://127.0.0.1:8000/api/v1/calls/ -H "Content-Type: application/json" ^
     -d "{\"location\":\"Rohini\",\"injured_count\":2,\"fire_involved\":true}"
curl http://127.0.0.1:8000/api/v1/calls/
```

Storage is in-memory, so the list empties when you stop the server — it is a demo
surface, not a system of record.

**The React frontend**, in a second terminal:

```
cd resource-allocation\emergency-dashboard\frontend
npm install
npm start
```

It opens at http://localhost:3000 and reads the API at `http://localhost:8000/api/v1`.
Log a call with the `curl` above and it appears in the list. Pages: current calls (`/`),
previous (`/previous`), dispatches (`/dispatches`), and a detail page at
`/call/<event_id>`.

> **`npm install` here used to fail outright, so the frontend had never been built.**
> `package.json` asked for `typescript@^5.9.0` while `react-scripts@5.0.1` requires a
> TypeScript 4 peer. npm 7+ enforces peer dependencies strictly, so the install aborted
> with `ERESOLVE`, `react-scripts` was never written to `node_modules`, and `npm start`
> and `npm run build` both died with *"'react-scripts' is not recognized"*. The app's own
> source was never the problem — it compiles clean.
>
> Fixed by pinning `typescript` to `^4.9.5`, the version react-scripts actually asks for,
> rather than passing `--legacy-peer-deps` to silence the check. One knock-on needed an
> `overrides` entry: react-scripts pulls `@types/node` transitively and unpinned, so it
> floated to 26.x, which is written in TypeScript 5 syntax that 4.9 cannot parse — 50
> syntax errors in `node_modules` and `tsc --noEmit` exiting 2 while `src/` was clean.
> Pinned to the 20.x LTS line. `npm install` now succeeds with no flags, `npm run build`
> compiles, and `tsc --noEmit` reports zero errors.

**Checking the frontend still works:**

```
cd resource-allocation\emergency-dashboard\frontend
npm test -- --watchAll=false
```

Expect `14 passed`, across `src/App.test.tsx` (the shell, routing, loading, empty, API
failure, and null-vs-zero casualty rendering) and `src/services/api.test.ts` (the
snake_case ↔ camelCase translation at the API boundary).

> **`npm test` used to report "No tests found", and the one test file could not run.**
> `tests/frontend/App.test.tsx` sat outside `src/`, where react-scripts' `testMatch` never
> looks. It also imported `../../src/App`, a path that does not exist (the app is under
> `frontend/src/`), and it needed `@testing-library/react` and `jest-dom`, neither of which
> was a dependency. Underneath all that its assertions targeted a navigation UI `App.tsx`
> does not have, and `/Emergency Dashboard/i` does not match the heading it actually
> renders, *"Emergency Call Dashboard"*. Same defect as the backend's `test_calls.py` — a
> test that appears in the tree as coverage that does not exist.
>
> Replaced by the two suites above, and each assertion was checked by breaking the source
> and confirming the test caught it: changing the heading fails 1, breaking the
> `event_id → eventId` mapping fails 2, dropping the `updated_at ?? created_at` fallback
> fails 1. The API boundary gets its own file because that translation is the only real
> logic in the frontend, and when it breaks nothing crashes — the dashboard just renders
> blank fields, which is the worst way for an emergency display to be wrong.

> **None of this had ever run.** `requirements.txt` asked pip for `json`, `wave`,
> `tempfile` and `subprocess` — all part of Python itself, so pip stopped on the first one
> and the Docker build died with it. Underneath that: imports naming classes that did not
> exist (`Call` in the models module, `Dispatcher` in the services module),
> `pydantic.BaseSettings` moved packages at pydantic v2, a required `SECRET_KEY` nothing
> supplied, an entry point written for React 18 against a React 17 pin, two source files
> that were never committed, and an API module whose exported names matched none of the
> ones its pages imported. All fixed. The `docker compose up` path is *not* verified —
> Docker is not installed on this machine — but the underlying build failure is gone.

The dispatch page is deliberately empty: `DispatcherService` exists in the backend but was
never wired to a route, so the frontend says so rather than showing a broken list.

**Checking the backend still works** (starts its own server on a free port and stops it
again — nothing to set up first):

```
call-agent\.venv\Scripts\python.exe resource-allocation\emergency-dashboard\tests\backend\calls_test.py
```

Expect `15/15 checks pass`. This replaces `tests/backend/test_calls.py`, which had never
executed: it imported `backend.app.main` — a package that does not exist at runtime, as
`app/db/session.py` already noted — so it failed on its second line and could not even be
collected. Every assumption in it was also wrong about this API: it sent field names the
schema has never had, addressed calls by integer id when the routes are keyed by
`event_id`, and expected 201/204 where both routes return 200.

---

## 5. Training kit (`training-kit/`)

For training a dispatch model on your own data (the data never leaves your machine):

Dependencies are already installed by the setup command. Edit `config.py` first — point
`DATA_PATH` at your file and map your column names — then:

```
cd training-kit
..\call-agent\.venv\Scripts\python.exe audit.py     REM do not skip this
..\call-agent\.venv\Scripts\python.exe prep.py
..\call-agent\.venv\Scripts\python.exe train.py
```

Why the audit step is mandatory is explained in [training-kit/README.md](training-kit/README.md).

---

## Troubleshooting (the demo)

| Problem | Fix |
|---|---|
| `No Python at 'C:\Users\<someone-else>\...'` | The `.venv` was copied from another machine. Delete `call-agent\.venv` and re-run the installer — it now detects and rebuilds this automatically |
| `The token '&&' is not a valid statement separator` | Windows PowerShell 5.1 has no `&&`. Use `;` or put each command on its own line |
| Double-clicking `START_HERE.bat` does nothing at all | Check your antivirus quarantine (the file calls `powershell -ExecutionPolicy Bypass`, a common heuristic trigger); make sure you **extracted** the ZIP rather than running from inside it; run `Get-ChildItem -Recurse \| Unblock-File` in the folder |
| Blue "Windows protected your PC" box | **More info → Run anyway** |
| "winget is missing" | Install **App Installer** from the Microsoft Store, then re-run |
| Python not found right after installing | Close the window and run the installer once more (PATH needs a fresh process) |
| Browser didn't open | Go to http://localhost:8501 manually |
| Nothing at that address / "Live" greyed out | Make sure the window is still open and setup finished; check Ollama is running |
| Whisper errors / "no module named whisper" | You ran the wrong Python — use `call-agent\.venv\Scripts\python.exe` |
| `torch` / `whisper` wheels fail to build | You're on Python 3.13+ (often the Microsoft Store alias). The installer requires a real 3.10–3.12 and skips the Store stub |

More detail: [call-agent/WINDOWS_SETUP.md](call-agent/WINDOWS_SETUP.md) and
[call-agent/RUNBOOK.md](call-agent/RUNBOOK.md).
