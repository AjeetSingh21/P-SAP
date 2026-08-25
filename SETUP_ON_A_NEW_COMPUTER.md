# Setting up PSAP on a brand new computer

This page is for someone who has just been handed this project and has **nothing**
installed — no Python, no Node, no Ollama, no Git. It assumes you are not a programmer.

There is one command that installs everything and starts the app. But there is a step
before it that you cannot skip, so please read the next section first.

---

## Step 0 — getting a copy of the project (read this, it is the part that trips people up)

**The GitHub repository is public**, so no account or access request is needed. Both of
these work for anyone:

- `git clone https://github.com/AjeetSingh21/P-SAP.git`
- the one-line web installer,
  `irm https://raw.githubusercontent.com/AjeetSingh21/P-SAP/main/call-agent/install.ps1 | iex`,
  which fetches the project *and* installs everything in one step.

Note the hyphen in `P-SAP` — that is the whole address, and the most common typo.

If you would rather not deal with Git at all, a ZIP works just as well. Both routes follow.

### Option A — someone sends you a ZIP (easiest, and you never need Git)

1. Download a ZIP from <https://github.com/AjeetSingh21/P-SAP> — green **`< > Code`**
   button → **Download ZIP** — or ask the project owner to send you one.
2. Save it, then **right-click the ZIP → Extract All**. You must extract it. Running
   things from inside the ZIP preview window does not work.
3. Put the extracted folder somewhere with a short, simple path — `C:\PSAP` is ideal.
   Avoid OneDrive folders and paths with spaces or accented characters.

One thing to check afterwards: if the ZIP was made from a computer where the project
already worked, it may contain a folder called `call-agent\.venv`. That folder belongs to
the *other* computer and will not work here. **Delete `call-agent\.venv` before you
start.** (The installer also spots this and rebuilds it, so this is belt-and-braces.)

### Option B — you are given access to the private repository

The owner adds your GitHub username under **Settings → Collaborators → Add people**, and
you accept the invitation GitHub emails you. After that you need Git, which a bare machine
does not have.

Install Git (Windows):

```
winget install -e --id Git.Git
```

**Close that window and open a new one** — Windows only notices newly installed programs
in a fresh window.

Turn on Git LFS (one time, per machine):

```
git lfs install
```

Then download the project:

```
git clone https://github.com/AjeetSingh21/P-SAP.git C:\PSAP
```

Why the `git lfs install` line matters: one 78 MB file in this project
(`call-agent\mtp1_eval\retune\gemma_adapter\adapter_model.safetensors`) is stored in Git
LFS. Clone without LFS switched on and you get a 130-byte text placeholder instead of the
real file, and the fine-tuned dispatcher then fails with a confusing error. Git for
Windows ships LFS in the box; the line above just switches it on. The installer checks
this file too and tells you if it is still a placeholder.

### About `winget`

`winget` is Windows' built-in app installer. The PSAP installer uses it to fetch Python,
Ollama and Node.js.

- **Windows 11** — `winget` is already there. Nothing to do.
- **Windows 10 and older** — it is not guaranteed. Open the **Microsoft Store**, search
  for **App Installer**, and install or update it. Then close and reopen your window.

Without `winget`, the installer stops and tells you so rather than half-finishing.

---

## Step 1 — the one command

Open the project folder (the one containing `setup.ps1`) and run the command for your
system.

**Windows** — open PowerShell in that folder and paste:

```
powershell -ExecutionPolicy Bypass -File setup.ps1
```

**Windows without touching a terminal at all** — double-click this file in the project
folder:

```
START_HERE.bat
```

(There is a second `START_HERE.bat` inside `call-agent\` — it is an old shortcut that just
runs the one above. Either works.)

**Mac / Linux** — open Terminal in that folder and paste:

```
bash setup.sh
```

That is the whole install. You do not need to install Python, Ollama or Node yourself.

---

## Step 2 — what that command actually does, and how long it takes

**First run: 10–20 minutes, and it needs an internet connection.** Later runs take
seconds, because every step checks what is already there and skips it.

It works through six numbered steps and prints each one:

| Step | What it does |
|---|---|
| `[1/6]` | Finds or installs **Python 3.11**. It deliberately refuses the Microsoft Store's fake `python.exe` and anything newer than 3.12, because the speech packages have no working versions there. |
| `[2/6]` | Builds the project's private Python environment in `call-agent\.venv` and installs every package into it. Then it checks that the speech recogniser will actually *load*, not just that it installed. |
| `[3/6]` | Installs **Ollama** (the program that runs the AI model on your machine) and downloads **gemma3:4b** — a one-time **3.3 GB** download. |
| `[4/6]` | Installs the Python packages for the coverage optimizer, the training kit and the dashboard backend. |
| `[5/6]` | Installs **Node.js** and the packages for the two React apps. |
| `[6/6]` | Starts the demo app and opens your browser at `http://localhost:8501`. |

Steps 3 and 5 are where the time goes.

### The two flags

```
powershell -ExecutionPolicy Bypass -File setup.ps1 -NoLaunch
```

Installs everything but does **not** start the app. Use this when you want to start the
live call console instead (see below).

```
powershell -ExecutionPolicy Bypass -File setup.ps1 -DemoOnly
```

Installs only the main demo and skips steps 4 and 5.

`-DemoOnly` is safe to use with the live call console. It did not used to be: the
console's web server (FastAPI and uvicorn) was only ever installed as a side effect of
step 4, which this flag skips, so the console failed with *"no module named uvicorn"* and
nothing explained why. Those packages now live in the call agent's own requirements and
arrive in step 2, which `-DemoOnly` keeps.

On Mac and Linux the same flags are spelled `--no-launch` and `--demo-only`.

---

## Step 3 — what you should see when it works

- A black window that prints `[1/6]`, `[2/6]`, … with green `[ok]` lines under each.
- Long silent stretches during step 3 and step 5. It prints `still working . . .` so you
  can tell it has not frozen.
- A green banner reading **INSTALL COMPLETE**.
- About twelve seconds later, **a browser tab opens by itself** at
  `http://localhost:8501` showing the 112 call demo.
- **Keep the black window open.** The app is running inside it. Closing it stops the app.

If Windows shows a blue **"Windows protected your PC"** box, click **More info → Run
anyway**. That appears only because the file arrived from the internet.

---

## Step 4 — running it again later

Same command, or double-click `START_HERE.bat` again. It skips everything already
installed and starts in seconds.

```
powershell -ExecutionPolicy Bypass -File setup.ps1
```

One thing must be running for the app to work: **Ollama**. On Windows it normally starts
itself with the computer. If the app says the model is unavailable, open a separate window
and run:

```
ollama serve
```

Leave that window open too.

---

## Step 5 — the live call console

This is the newer, more impressive way to run the project: a real phone-call console in
your browser. You **speak**, the agent transcribes you, asks follow-up questions out loud
until it knows how many people are hurt, where they are, and what the hazards are — and
only then dispatches an ambulance.

It is a separate server from the Streamlit demo. Start it like this.

First, install without launching the demo:

```
powershell -ExecutionPolicy Bypass -File setup.ps1 -NoLaunch
```

Then move into the `call-agent` folder inside the project (replace `C:\PSAP` with wherever
you put it):

```
cd C:\PSAP\call-agent
```

```
.venv\Scripts\python.exe -m uvicorn console.server:app --port 8600
```

Then open:

```
http://localhost:8600
```

On Mac / Linux the middle line is:

```
.venv/bin/python -m uvicorn console.server:app --port 8600
```

**It takes about a minute to start.** The server loads the speech model and PyTorch before
it answers anything. That is normal.

**Check it is healthy** before you start a call — open this address, or run the command:

```
http://localhost:8600/api/health
```

```
curl http://localhost:8600/api/health
```

A healthy console answers exactly this:

```
{"whisper":true,"ollama":true,"optimizer":true,"policy":true,"detail":{}}
```

Any `false` comes with a plain-English explanation inside `detail` telling you what is
missing and how to fix it.

**What you'll see on the page:** a "Start call" button, a live microphone level meter, the
conversation as it happens, an "Information gathered" panel that fills in as the agent
learns each fact, pipeline timings, and finally a dispatch card naming the actual
ambulance, base and hospital.

> **Use `http://localhost:8600`, not your computer's name or IP address.** Browsers only
> allow microphone access on `localhost` or on HTTPS. The console detects this and warns
> you, but it is easier to just use the right address.

---

## Step 6 — two things a human has to do, and no installer can

Both of these will come up the first time you use the console. Neither is a bug.

### 1. Give the browser permission to use the microphone

The first time you press **Start call**, the browser asks whether this page may use your
microphone. **Click Allow.**

If you miss it, or click Block, the console keeps working but says **"No microphone"** and
you have to type the caller's words instead. To fix it in Chrome or Edge: click the small
icon at the left of the address bar → **Site settings** → set **Microphone** to **Allow**
→ reload the page.

### 2. Install a Hindi voice, or the agent cannot speak Hindi

The agent understands and answers Hindi callers. But it *speaks* using the voices
installed in Windows, and a fresh Windows has no Hindi voice. Without one, the agent's
Hindi questions appear in the transcript as text but are never read aloud. The console
shows a banner saying so.

To fix it:

**Windows Settings → Time & Language → Speech → Manage voices → Add voices → Hindi**

Then reload the console page. This is a two-minute job and it is the only way — nothing in
the installer can add a system voice for you.

---

## Step 7 — proving it works

### The main test suite — seven gates

Ollama must be running first. Then, from the project folder:

```
call-agent\.venv\Scripts\python.exe call-agent\run_tests.py
```

It runs seven tests in order and prints a PASS/FAIL summary. All seven are **gates** — if
any fails, the whole run fails:

| Test | What it proves |
|---|---|
| `junk_guard_test.py` | a garbled speech decode is refused, and real speech is not |
| `hindi_call_test.py` | a Hindi caller is understood, and answered, in Hindi |
| `handoff_test.py` | hand-back to a human fires when it must, and not otherwise |
| `clarify_fold_test.py` | a caller's answer survives being folded into the incident |
| `stress_test.py` | 28 hostile calls, each asserting a dispatch outcome |
| `cue_safety.py` | 5,000 degraded transcripts scanned for dangerous word collisions |
| `pipeline_test.py` | 8 scenarios end to end, real speech through real speech recognition |

Expect this to take a while — `cue_safety` alone is about 6 minutes and `pipeline_test`
about 3. Add `--full` to also score 30 calls for accuracy (about 11 minutes more); that
last one is a measurement and reports rather than passes or fails.

If Ollama is not running, or the model tag is missing, the suite refuses to start and
prints the exact command to fix it.

### The console test

The console server must already be running on port 8600. Then, from `call-agent`:

```
cd C:\PSAP\call-agent
```

```
.venv\Scripts\python.exe console\console_test.py
```

It drives the console over HTTP exactly as the browser does — real audio, real
transcription, real dispatch — and prints a summary table. If the server is still starting
up, give it a grace period:

```
.venv\Scripts\python.exe console\console_test.py --wait 90
```

### The dashboard test

This one starts and stops its own server, so nothing needs to be running first:

```
call-agent\.venv\Scripts\python.exe resource-allocation\emergency-dashboard\tests\backend\calls_test.py
```

Expect `15/15 checks pass`.

> Always use `call-agent\.venv\Scripts\python.exe`, never plain `python`. The speech
> packages exist only inside the project's own environment.

---

## What the computer actually needs

Be realistic about this. The project runs a language model **and** a speech model on your
own machine, at the same time.

**Memory is the binding constraint.**

- The local AI model sits in memory at about **2.6 GB** for as long as it is loaded —
  measured on the development machine.
- The speech recogniser needs roughly another **400 MB** while it is transcribing.
- The development machine has **7.4 GB** of RAM. On it, the Streamlit demo (port 8501) and
  the live call console (port 8600) **cannot both run**. There is not enough memory left.
  Run one or the other, not both.

**If the machine has less than about 8 GB**, expect this message during a voice turn:

> Not enough free memory to run speech recognition on this machine.

The call does not die when that happens — you can keep going by typing what the caller
says instead of speaking it. Closing the Streamlit app, or running `ollama stop`, frees
the most memory.

More RAM would remove the squeeze, but this has only ever been run on 7.4 GB here, so no
promise is made about how smooth 16 GB feels.

**Disk:** the local model is 3.3 GB and the Python environment measures another 1.8 GB, so
budget about **5 GB**, plus more if you let it install the Node components.

**Internet:** needed for the first install only. After that everything runs offline — no
accounts, no API keys, nothing leaves the machine.

---

## Troubleshooting — the things that actually go wrong here

| What you see | What to do |
|---|---|
| `git clone` says **repository not found** | Check the address, including the hyphen: `https://github.com/AjeetSingh21/P-SAP.git`. The repository is public, so no access is needed. |
| The `irm … \| iex` one-liner returns **404** | Almost always the hyphen in `P-SAP` being dropped. Re-copy the line from Step 0. |
| **"winget is missing"** | Open the Microsoft Store, install **App Installer**, close the window, and run the installer again. |
| **"Python was installed but is not visible yet"** | Close the window completely and run the installer once more. Windows only shows new programs to freshly opened windows. |
| **"An Application Control policy has blocked this file"**, or voice input reported unavailable | Windows Smart App Control is blocking an unsigned file inside the speech package. The installer falls back to a second speech engine automatically, so usually nothing is lost. Turning Smart App Control off is **permanent** — Windows cannot switch it back on without resetting the PC — so do not do it casually. Typed calls and the sample calls are unaffected either way. |
| Blue **"Windows protected your PC"** box | **More info → Run anyway**. |
| Double-clicking `START_HERE.bat` does nothing | Check your antivirus quarantine, and make sure you **extracted** the ZIP rather than opening it in place. |
| **Not enough free memory** during a voice turn | Close the other app. The Streamlit demo and the console cannot share this machine. `ollama stop` also frees ~2.6 GB. Meanwhile, type instead of speaking. |
| The app or console says the **model is unavailable** | Ollama is not running. Open a separate window, run `ollama serve`, and leave it open. |
| The console says **"No microphone"** | The browser permission was blocked. Click the icon at the left of the address bar → Site settings → Microphone → Allow → reload. |
| The console warns **microphone needs localhost or HTTPS** | You opened it by machine name or IP. Use `http://localhost:8600`. |
| The console says **"No Hindi voice installed"** | Windows Settings → Time & Language → Speech → Manage voices → Add voices → Hindi, then reload. |
| The console will not start: **no module named uvicorn** | An install from before these packages moved into the call agent's own requirements. Run the installer again — it will pick them up. |
| `No Python at 'C:\Users\someone-else\...'` | The `call-agent\.venv` folder came from another computer. Delete it and run the installer again. |
| **"no module named whisper"** | You used plain `python`. Use `call-agent\.venv\Scripts\python.exe`. |
| The browser never opened | Go to `http://localhost:8501` yourself. |

---

## Where to go next

- [`HOW_TO_RUN.md`](HOW_TO_RUN.md) — every other runnable piece: the coverage optimizer,
  the city simulation, the emergency dashboard, the training kit.
- [`README.md`](README.md) — what the project is and how the parts fit together.
- [`call-agent/DEMO_SCRIPT.md`](call-agent/DEMO_SCRIPT.md) — a guided five-minute
  walkthrough of the demo.
- [`call-agent/RUNBOOK.md`](call-agent/RUNBOOK.md) — every test, run individually, and
  what each one proves.
