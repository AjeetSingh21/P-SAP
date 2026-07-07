# Mentor Demo — Script & Talking Points

## 0. Before the meeting (2 min setup)
1. Make sure **Ollama is running** (the local model server):
   ```bash
   ollama list        # should show gemma3:7b
   ```
   If it errors, open the Ollama app (or run `ollama serve`).
2. **Start the app:**
   ```bash
   cd ~/Desktop/PSAP/PSAP && ./run.sh
   ```
   Open **http://localhost:8501**. It should already show
   **Run mode = 🔴 Live — real model** and **LLM = Gemma 3**.
3. Do **one warm-up run** yourself before they arrive (first model call is the
   slowest — after that it's fast).

## 1a. The "wow" — speak a real call 🎤 (fully live, offline)
At the top, switch **Call source → 🎤 Record your own**.
1. Tap the mic, say something like: *"There's a car accident on the highway, two
   people are injured."* Tap to stop.
2. Click **Transcribe & process**.
3. Point out the chain: *"Real microphone audio → **Whisper** transcribes it
   locally → **Gemma-3** extracts the incident → dispatch — all on this laptop,
   no internet."*
This path makes **ASR genuinely live too** (real Whisper), so the only simulated
piece left is the spoken reply back to the caller.

## 1b. The 90-second walkthrough (sample calls — what to click)
1. Point at the top: *"This is the AI emergency call-taker — one screen, end to end."*
2. **Section 1** — leave the engines as-is (ASR / Gemma-3 / TTS). Pick a sample
   call from the dropdown (a **fire** or **accident** one demos well). Click
   **🔴 Run call — LIVE**.
   - While it thinks (~a few seconds): *"That's a real Gemma-3 model running
     locally on this laptop — no internet, no API."*
3. **Section 2** — show the **Conversation** and the **Extracted incident**
   (type / severity / location / services), green ticks vs. ground truth.
4. **Section 3** — the **Recommended dispatch** (🚑 / 🚓 / 🚒).
5. Scroll down → expand **📊 Full evaluation study** to show the 80-combination
   comparison exists.

## 2. What to say (honest, 3 sentences)
> "The pipeline runs **live and fully offline** on a local Gemma-3 model — it
> reads the call, extracts the structured incident, and recommends the dispatch
> in real time.
> I also ran a **real measured evaluation**, and found the shipped simulation
> overstates accuracy — measured accuracy is about **0.73**, not the simulated
> ~0.95+.
> The speech-to-text / text-to-speech layer is **simulated** here, because I feed
> it call **transcripts** rather than live microphone audio."

## 3. Likely questions → your answers
- **"Is this actually running the model, or is it faked?"**
  → *"Real inference — local Gemma-3 via Ollama. I can toggle to Simulated mode to
  show the difference, and I have a measured-vs-simulated comparison."*
- **"Does it handle real phone calls / audio?"**
  → *"Not yet — inputs here are transcripts. The real-audio path exists in code
  (`call.py`) but I haven't tested it live; that's the next step."*
- **"Why is accuracy only ~0.73?"**
  → *"Two reasons: strict exact-match is harsh (e.g. 'our apartment' vs
  'apartment'), and the reference labels are themselves machine-generated, so some
  'errors' are label noise. Location and services score ~1.0; the weaker fields
  (severity, emotion) are subjective."*
- **"What about the fine-tuned model?"**
  → *"I evaluated it honestly and it underperforms — a valuable negative result.
  The working path is a strong general model (local Gemma-3), which is the
  recommendation."*

## 4. The one number to remember
**Measured ~0.73 accuracy, running locally with no quota** — and the honest
finding that the **simulation overstated it by ~20–30 points**.

*(Full numbers: `MENTOR_SUMMARY.md`. Measured report: `mtp2_eval/mtp2_measured_report.md`.)*
