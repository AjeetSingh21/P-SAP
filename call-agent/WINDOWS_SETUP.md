# PSAP Call Agent — Windows 11

> **The repository is private.** The GitHub links on this page work only for accounts that
> have been given access — everyone else gets a 404. If someone sent you this project, they
> most likely sent a ZIP of the folder; extract that and skip to Step 3.

## ⭐ Easiest way (no coding — just download and double-click)

**Step 1 — Get the project**
If you have repo access: go to <https://github.com/AjeetSingh21/PSAP> → click the green
**`< > Code`** button → **Download ZIP**. Otherwise use the ZIP you were sent. Then
**right-click the ZIP → Extract All**.

**Step 2 — Open the folder**
Open the extracted folder.

**Step 3 — Double-click `START_HERE.bat`**
That's it. It automatically installs everything it needs (Python, Ollama, the
model, all packages) and then opens the app in your browser.

- The **first** run takes about **10–20 minutes** and needs internet — it's
  downloading the tools and the local AI model. Later runs start in seconds.
- A **black window** will appear — that's normal. **Keep it open.** The app is
  running inside it. A **browser tab opens by itself** when it's ready
  (`http://localhost:8501`).
- If Windows shows a blue **"Windows protected your PC"** box, click
  **More info → Run anyway** (it's just because the file came from the internet).

**To stop the app:** close the black window.
**To run it again later:** double-click `START_HERE.bat` again (it'll be quick).

Everything runs **locally on your PC** — no accounts, no API keys, no cloud. (Sarvam AI
appears as an opt-in tickbox only if you add a `SARVAM_API_KEY` to `.env`; leave it alone
and nothing leaves the machine.)

---

## 💻 Or: one command in a terminal (VS Code / PowerShell)

With the folder already extracted, open **VS Code** (or Windows **PowerShell**), open a
terminal in that folder, then paste this **one line** and press Enter:

```powershell
powershell -ExecutionPolicy Bypass -File call-agent\bootstrap.ps1
```

That installs **Python, Ollama, all packages, and the model**, then opens the app in your
browser. Keep the terminal open while it runs. (In VS Code, use a **PowerShell** terminal —
the default on Windows.)

> There is also a `call-agent\install.ps1`, meant to be fetched straight off the web with
> `irm … | iex` so it downloads the project for you as well. That cannot work while the
> repository is private — the raw URL 404s — so it is kept for the day the repo is
> published rather than used today.

---

## What you'll see
- A live 112/911 call demo — pick a sample call, press **Run call**, and the
  local AI reads it and extracts the incident.
- **Quick dispatch** — it recommends ambulance / police / fire.
- Optional pages for recording your own voice and a fine-tuned model (see below).

---

## Optional extras (only if you want them)

**🤖 Fine-tuned dispatcher button** — needs the gated `gemma-2b` model, which
requires a free HuggingFace login the automatic installer can't do for you:
1. Free account at <https://huggingface.co> → open
   <https://huggingface.co/google/gemma-2b-it> → click **Agree and access**.
2. Token at <https://huggingface.co/settings/tokens> (type *Read*).
3. In the `PSAP-main` folder, hold **Shift + right-click → Open PowerShell here**, then:
   ```
   .\.venv\Scripts\activate.bat
   huggingface-cli login
   ```
   Paste the token. The first click of the button downloads ~5 GB once.

**🎤 Voice input** — same PowerShell window: `pip install openai-whisper`, then restart the app.

---

## Advanced / manual install (for developers)
If you'd rather do it by hand, install **Python 3.11** and **Ollama** yourself, then:
```
setup_windows.bat      REM installs packages + pulls the model
run_windows.bat        REM starts the app
```

## Troubleshooting
- **Blue "Windows protected your PC" box** → **More info → Run anyway**.
- **"winget is missing"** → open Microsoft Store, install **App Installer**, re-run `START_HERE.bat`.
- **It says Python isn't visible after installing** → close the window and double-click `START_HERE.bat` once more.
- **Browser didn't open** → open a browser and go to `http://localhost:8501` manually.
- **Nothing at that address / "Live" greyed out** → make sure the black window is still open and finished setup; check the Ollama app is running.
