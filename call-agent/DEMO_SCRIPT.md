# Mentor Demo — Script & Talking Points

## 0. Before the meeting (3 min setup)
1. Make sure **Ollama is running** (the local model server):
   ```
   ollama list        # should show gemma3:7b
   ```
   If it errors, open the Ollama app (or run `ollama serve`).

   > If the tag is missing: `ollama pull gemma3:4b` then `ollama cp gemma3:4b gemma3:7b`
   > (or the 1B, `ollama pull gemma3:1b`, on a machine short on memory).
   > The backend hardcodes the tag `gemma3:7b`, but Gemma 3 has **no 7B variant** — the
   > tag is a local alias for whichever weights you pulled. Check which one is loaded with
   > `ollama list`: 815 MB is the 1B, 3.3 GB is the 4B. The app also names the real model
   > on screen. If asked in the demo, say so plainly: it is a small model running offline
   > on a laptop, which is the point. The report's local-model numbers came from the 1B.

2. **Start the app** (Windows):
   ```
   cd D:\PSAP\call-agent\frontend
   ..\.venv\Scripts\python.exe -m streamlit run streamlit_app.py
   ```
   Open **http://localhost:8501**.

3. **Do one warm-up voice recording yourself before she arrives.** The first Whisper call
   loads the model into memory and takes ~30 seconds; every one after is fast. Warm it up
   or the demo opens with a 30-second stall.

4. *(Recommended, ~10 min)* Prove the whole chain still works before she walks in:
   ```
   D:\PSAP\call-agent\.venv\Scripts\python.exe D:\PSAP\call-agent\run_tests.py
   ```
   This runs all three gates in order and prints a summary. Expect:

   ```
     PASS     stress_test.py         4.6s
     PASS     cue_safety.py        349.3s
     PASS     pipeline_test.py     172.4s
     All gates pass.
   ```

   `pipeline_test.py` alone drives **eight** spoken scenarios through
   voice -> Agent 1 -> Agent 2 -> optimizer and prints **8/8 scenarios pass**.

---

## 1. The demo — speak a call, and let the agent interrogate you 🎤
This is the whole story in one interaction. Switch **Call source -> 🎤 Record your own**.

**Step 1 — say a deliberately incomplete call.** Tap the mic and say:

> *"There has been a bad car crash on Ring Road near Karol Bagh. Two people are injured
> and one man is bleeding badly."*

Tap to stop, click **Transcribe & process**.

**Step 2 — show the chain.** Point at the transcript:
> *"Real microphone audio -> Whisper transcribes it locally -> Gemma-3 extracts the
> incident. All on this laptop. No internet, no API key."*

**Step 3 — THE MOMENT. Whisper will probably mishear "Karol Bagh".** It usually comes out
as *"Carol Bogg"* or similar. Don't hide it — **this is the best part of the demo**:

> *"Watch — the agent has noticed that its own location can't be routed to any zone in
> Delhi. So it's asking me to confirm it, exactly like a human call-taker would."*

Answer the question out loud (there's a mic on the question too). The location corrects,
and the zone match jumps from a wrong district to **KAROL BAGH at 0.90**.

**Step 4 — it asks about hazards.** Answer: *"Petrol is leaking from one of the cars."*
Watch a **fire engine get added** — while the incident correctly stays an `accident`.

**Step 5 — the dispatch.** Point at the unit count:
> *"That police count isn't invented — it's the 75th percentile of what real dispatchers
> actually sent to 8,886 real accident incidents in the January 2019 Delhi log."*

**Step 6 — the optimizer.** A specific ambulance, from a specific base, to a specific
hospital, with the **30-minute chain** broken down leg by leg.

---

## 2. What to say (honest, 3 sentences)
> "The whole chain runs **live and fully offline** — real microphone audio, local Whisper,
> local Gemma-3, and a deterministic engine that picks the vehicle and the hospital.
> The **LLM never picks the ambulance**: understanding the call is the model's job,
> selecting a vehicle is a geo-engine's job, and the number of vehicles comes from a table
> learned from 77,342 real dispatches.
> Measured end-to-end task success is **0.37–0.47** across five runs — it works, but it
> is not yet accurate enough to deploy, and that is the honest headline."

---

## 3. Likely questions -> your answers

- **"Is the AI choosing which ambulance to send?"**
  → *"No, and that's deliberate. An LLM asked 'which ambulance is nearest' will hallucinate
  a plausible answer, and a plausible wrong answer is the worst failure mode an emergency
  system can have. The model understands the call; a deterministic geo-engine over the road
  network picks the vehicle, the hospital and the ETA."*

- **"Does it handle real audio?"**
  → *"Yes — that's real microphone audio through Whisper, running locally. You just spoke
  into it."*

- **"Why is end-to-end accuracy only ~0.4?"**
  → *"Error compounds across the handoff: the dispatch is only as good as the extraction
  feeding it, and this is a 1-billion-parameter model running on a laptop. Agent 2 on its
  own is perfect — 1.000 service-F1 on a clean incident — so the loss is all in the
  reading, not the deciding. The remaining work is accuracy, not plumbing."*

- **"Show me it's really the extraction's fault."**
  → *"Compare two runs. The run where extraction scored 0.79 gave a 0.941 end-to-end
  dispatch F1; the run where extraction scored 0.84 gave 0.965. Same dispatch code, same
  30 calls — the only thing that changed was what it was handed."*

- **"Is that number stable?"**  ← **expect this one, and lead with it**
  → *"No, and I'd rather say so than quote you my best run. Five runs on the same 30 calls
  gave 0.433, 0.400, 0.367, 0.400 and 0.467. It's a 1B model, so it isn't deterministic,
  and at n=30 a single call is worth 3.3 points — so that spread is about three calls. I
  quote the range, 0.37 to 0.47."*

- **"Then what IS stable?"** — the honest answer, and the better one:
  → *"Agent 2 given a clean incident scores exactly 1.000 service-F1, in every single run,
  because that half is a lookup table, not a model. What moves is Agent 2's END-TO-END
  score — 0.941 to 0.965 — and it moves because it's being fed by the extraction. When the
  reading was better, the dispatch got better with it. That's the compounding-error thesis
  showing up directly in the measurements: the deciding half never fails on its own, it
  only fails on what it's handed."*

- **"Your earlier report said location accuracy was 1.00 — what changed?"**
  → *"I found the metric was broken. The dataset's `location` ground truth is six generic
  nouns — house, street, shop, highway, apartment, parking area. Not one real address. An
  extractor that answers 'street' scores 0.87; one that answers 'Connaught Place' scores
  0.47 — and 'street' fuzzy-matches PARLIAMENT STREET at 0.90 confidence and dispatches
  there. The metric was rewarding the answer that confidently sends the ambulance to the
  wrong place. I report the zone-match rate instead."*

- **"Why does one ambulance show an ETA of 0.0 minutes?"**
  → *"Honest limitation: travel is measured between zone centroids, so a unit based inside
  the zone it's sent to computes as zero travel. It understates in-zone response times. The
  geometry is zone-level, not street-level."*

- **"What about the fine-tuned model?"**
  → *"The original fine-tune was broken — it emitted the target schema 0.7% of the time. I
  retrained it properly and it now scores 0.966 on held-out data. The failure was the
  training setup, not the model. But the OOD test showed the `vehicles` field doesn't
  transfer — it was copying a leaked call-sign, not reasoning."*

---

## 4. The one number to remember
**End-to-end task success = 0.37–0.47** (five runs), on a fully offline 1B model — plus
the flaws I found
in **my own benchmark** (a scoring bug that punished correct fire dispatches, a location
label that rewards mis-geocoding, and a severity label that re-encodes the caller's
emotion). Finding those is the contribution; hiding them would have been the failure.

Re-measure it live with `run_tests.py --full` if she wants to watch.

*(Full numbers: `MENTOR_SUMMARY.md`. Voice end-to-end test: `mtp2_eval/pipeline_test.py`.)*
