# Running PSAP on your Mac (16 GB M-series) — full setup guide

This guide gets **both** things running on your MacBook Air, with **no API limits**:

- **Track A** — your **fine-tuned Gemma model** (MTP-1 allocator): make it run and see its output.
- **Track B** — the **measured Call-Agent evaluation** (MTP-2) using **local models** (unlimited, free, no quota).

Everything here runs **without touching your backend code**. Copy-paste the blocks in order.

---

## Step 1 — First-time Mac setup (only once, on a brand-new Mac)

Open **Terminal** (press ⌘-Space, type `Terminal`, hit Enter) and run these **one at a time**:

**1a. Developer tools** (gives you `git` + build tools). A popup appears — click **Install**, wait a few minutes:
```bash
xcode-select --install
```

**1b. Homebrew** (a package manager for command-line tools):
```bash
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
```
When it finishes it prints a **"Next steps"** note with two lines (an `echo` and an `eval`) — copy-paste and run those; they add Homebrew to your PATH. On Apple-Silicon Macs they are:
```bash
echo 'eval "$(/opt/homebrew/bin/brew shellenv)"' >> ~/.zprofile
eval "$(/opt/homebrew/bin/brew shellenv)"
```

**1c. Python + Ollama** (Ollama = the local-model runner for Track B):
```bash
brew install python ollama
```

**1d. Check it worked:**
```bash
python3 --version     # should print Python 3.11 or 3.12
```

---

## Step 2 — Copy the project onto the Mac

The scripts need **two folders side by side**: `PSAP` and `PSAP II`.

**Easiest way (cloud):** on the Windows PC, zip the `PSAP` and `PSAP II` folders
(right-click → *Send to → Compressed (zipped) folder*), upload to Google Drive
(or iCloud/Dropbox), then download + unzip on the Mac so you end up with:

```text
~/PSAP-project/PSAP
~/PSAP-project/PSAP II
```

(You can leave out the big `PSAP/Media/` videos to save space — not needed here. But
**do** keep `PSAP II/PSAP/gemma_psap_finetuned/` — that folder *is* your fine-tuned model.)

Then point Terminal at the project:
```bash
cd ~/PSAP-project/PSAP
```

> You do **not** need the `.env` / API keys for this guide — the Mac work is all local.

---

## Step 3 — Python environment

```bash
python3 -m venv .venv             # make an isolated environment
source .venv/bin/activate         # activate it  (run this each new Terminal session)
pip install --upgrade pip
pip install pandas numpy matplotlib streamlit altair
```

---

## Track A — your fine-tuned Gemma model (MTP-1)

**A1. Install the ML libraries:**
```bash
pip install -r frontend/requirements-finetuned.txt
```

**A2. Log in to Hugging Face** (one-time — the base model `google/gemma-2b-it` is "gated"):
1. Make a free account at https://huggingface.co and **accept the license** at
   https://huggingface.co/google/gemma-2b-it (click *Agree*).
2. Create a token at https://huggingface.co/settings/tokens (type: *Read*).
3. In Terminal:
   ```bash
   huggingface-cli login          # paste the token when asked
   ```

**A3. Run it** (first run downloads the ~5 GB base model, then it's fast):
```bash
python mtp1_eval/run_finetuned.py
```
You'll see the model read 3 sample calls and print its resource recommendations.
👉 **Note the format of one of those outputs** — the head-to-head benchmark scoring
(fine-tuned model vs. the 4 already scored) is built around its exact format.

**A4. See it live in the app** (the clickable demo):
```bash
python -m streamlit run frontend/streamlit_app.py
```
In the browser: **🎧 Live Call Demo → Run call** → then **🚑 Resource Allocation →**
engine **"Fine-tuned Gemma" → Run fine-tuned allocator**.

---

## Track B — measured Call-Agent eval with local models (MTP-2)

**B1. Start Ollama** (you already installed it in Step 1c):
```bash
ollama serve
```
Leave that running, and open a **second** Terminal tab for the next commands
(remember to `cd ~/PSAP-project/PSAP` and `source .venv/bin/activate` in the new tab).

**B2. Download a model** (Gemma 3 4B — ~3.3 GB). This is the same model the Windows
installer pulls, so both platforms measure the same thing:
```bash
ollama pull gemma3:4b
ollama cp gemma3:4b gemma3:7b     # the backend hardcodes the tag `gemma3:7b`
# optional, to compare more local models later:
# ollama pull llama2:7b
# ollama pull mistral:7b
```

On a machine short on memory, use the 1B instead (~815 MB) and alias it the same way:
```bash
ollama pull gemma3:1b
ollama cp gemma3:1b gemma3:7b
```

> **Why the `cp`.** The backend asks Ollama for a model tagged `gemma3:7b`, but **no such
> model exists** — Gemma 3 ships as 1B / 4B / 12B / 27B and there is no 7B. `ollama pull
> gemma3:7b` therefore fails. The second line creates a local alias so the backend's
> hardcoded tag resolves to whichever weights you pulled.
>
> So `gemma3_7b` is a code identifier, not a size claim, and the local model in this
> project is whatever you aliased. The app reads the real size back from Ollama and
> names it on screen, so the display never claims the wrong model.
>
> **Which one produced the published numbers.** Every "local model" figure in the reports
> was produced by the **1B** (999.89M params, Q4_K_M) — that was what was aliased when the
> evaluations were run. Running the 4B will *not* reproduce those numbers; it should score
> higher. If you are checking the reported figures, alias the 1B. If you want the system at
> its best, alias the 4B.

**B3. Run the measured evaluation** — no quota, so use a real sample size:
```bash
python mtp2_eval/measure.py --backend gemma3_7b --n 50 --delay 0
```
This runs the real extractor on 50 calls locally and compares it to the simulated
numbers (same three-way table + charts as before). Bump `--n` to 100+ once you see it
working. Swap `--backend llama2_7b` / `mistral_7b` to compare the local models.

> First call may be slow while Ollama loads the model. If you ever get a timeout,
> "warm it up" once with: `ollama run gemma3:7b "hi"` then re-run.

---

## Where the results land

| What | Where |
|---|---|
| Fine-tuned model output | printed in Terminal (Track A3) |
| Measured MTP-2 report | `mtp2_eval/mtp2_measured_report.md` |
| MTP-2 charts | `mtp2_eval/chart_sim_vs_real.png`, `chart_per_field.png` |
| Per-call detail | `mtp2_eval/mtp2_measured_percall.csv` |

---

## Troubleshooting

- **"gated repo" / 401 on the base model** → you missed A2 (accept license + `huggingface-cli login`).
- **`ollama: command not found` / connection refused** → Ollama isn't installed or isn't running (open the app / `ollama serve`).
- **Timeout on the first local call** → warm up: `ollama run gemma3:7b "hi"`, then re-run.
- **Slow or warm laptop** → normal on a fanless Air for longer runs; run one model at a time and keep `--n` modest.
- **Disk space** → keep ~10–15 GB free (base Gemma ~5 GB + each Ollama model ~5 GB).

If anything errors, check the message against the troubleshooting notes above — none of this touches the backend code.
