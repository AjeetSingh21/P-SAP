# PSAP Call Agent — how to run it, and how it works

Everything below is runnable on this machine, live, in front of someone.

> **One rule before anything else.** Use the project's Python, not the system one:
>
> ```
> call-agent\.venv\Scripts\python.exe        <-- this
> python                                     <-- NOT this (it has no Whisper)
> ```
>
> Whisper (the speech recogniser) is installed in the project's virtual environment only. If you
> run the wrong Python it will tell you so and print the right command.

---

## 0. Start the local model (once)

The agent reads calls with **Gemma 3**, running locally through **Ollama**. Nothing leaves the
machine — which matters, because these are emergency calls.

```
ollama serve
```

Leave it running in its own window. Everything below needs it.

---

## 1. The demo: run the app

```
cd call-agent
.venv\Scripts\python.exe -m streamlit run frontend\streamlit_app.py
```

It opens in the browser. You can **speak a call** into it, or type one. It will show, step by
step: what it heard → what it understood → what it dispatches → which ambulance, from which base,
to which hospital → what the hospital is told before the ambulance arrives.

---

## 2. The live tests (this is what to show her)

Run these in order. Each one is a real test with a pass/fail — not a demo script.

### a) The whole chain, voice in → ambulance out  (~4 min)

```
cd call-agent\mtp2_eval
..\.venv\Scripts\python.exe pipeline_test.py
```

**8 scenarios, nothing mocked.** Real speech is synthesised, fed through real Whisper, read by the
real model, dispatched by the real dispatcher, routed by the real fleet optimizer. Whisper
genuinely mishears things — that is the point, and the test sees exactly what an operator would.

Expect: `8/8 scenarios pass`.

### b) Trying to break it  (~10 seconds)

```
..\.venv\Scripts\python.exe stress_test.py
```

**28 hostile cases.** Empty input. Garbage. A model that returns nothing. A caller who
contradicts the model. Hindi. Devanagari. A caller who says "nobody is hurt".

Every case asserts a **dispatch outcome**, because a crash is not the failure that matters here —
a plausible-looking WRONG ambulance is.

Expect: `28/28 passed`.

### c) The safety scan  (~3 min)

```
..\.venv\Scripts\python.exe cue_safety.py
```

**5,000 ASR-degraded transcripts.** This is the one to talk about — see "the bug that would have
killed someone" below.

Expect: `PASS — no dangerous collisions, no type corruptions`.

### d) Accuracy on 30 real calls  (~11 min)

```
..\.venv\Scripts\python.exe e2e_live.py
```

Scores every field against ground truth and reports dispatch precision/recall. Slow, because it
is 30 real calls through a real model. Run it before she arrives and show the numbers.

### e) Does ASKING help?  (~11 min)

```
..\.venv\Scripts\python.exe e2e_dialogue.py --arm responsive
```

The agent asks clarifying questions instead of guessing. **Location accuracy roughly doubles.**
This is the strongest evidence that the two-agent design is right.

---

## 3. How it actually works

A 112 call comes in. Four stages, and the split between them is the whole design.

```
  the caller's voice
        |
        v
  [ Whisper ]            speech -> text.  Mishears things. That is assumed, not wished away.
        |
        v
  [ AGENT 1 : understand ]        frontend/extract_v2.py
        |                         Gemma reads the call and fills in a form: what happened, how
        |                         bad, where, who is hurt, what is dangerous, how the caller sounds.
        |                         Then DETERMINISTIC RULES correct it, because a 1B model on a
        |                         mangled transcript is not to be trusted alone.
        v
  [ AGENT 2 : decide ]            frontend/streamlit_app.py :: rule_based_dispatch
        |                         Which services, how many vehicles.
        |                         *** THE LLM NEVER PICKS THE AMBULANCE. ***
        |                         A deterministic table does, and the counts were learned from
        |                         329,756 real Delhi dispatches — not invented.
        v
  [ OPTIMIZER ]                   frontend/fleet_dispatcher.py
        |                         WHICH ambulance, from WHICH base, to WHICH hospital, and does
        |                         the whole chain close inside the 30-minute standard.
        v
  [ PRE-ARRIVAL ]                 frontend/prearrival.py
                                  What the hospital is told BEFORE the ambulance arrives, so the
                                  trauma team is standing up while it is still driving.
```

### Why two agents and not one

Because an LLM should never choose a vehicle. It should read the call; a table should dispatch.
If a model hallucinates on the reading, an operator can see that. If it hallucinates on the
dispatch, nobody sees anything — an ambulance just goes to the wrong place.

### The one rule that decides every design argument

> **Under-triage kills. Over-triage costs money.**

Sending too little is the error that ends someone's life. Sending too much wastes a van. Those
costs are not symmetric, so the code is not symmetric: **when the system is unsure, it sends
help.** Every ambiguous case in every test asserts the safe side, not the "correct" side.

That is why:
- a wrong **incident type** is treated as fatal (it reroutes the vehicle: police instead of an
  ambulance), so its matching rules are strict;
- **severity** is allowed to be less certain, because it can only ever RAISE the response;
- a **missing** field means "I cannot tell", never "nobody is hurt".

---

## 4. The bug that would have killed someone

Worth telling, because it is the whole argument for testing this way.

Every medical call in the dataset contains the sentence **"they LOOK very weak."**

Speech recognition garbles characters. One flipped letter turns `look` into **`loot`** — and
`loot` was a **crime** cue. The match was exact. No fuzzy threshold, nothing "wrong" in the
matching logic: the corrupted word simply *was* the cue.

So the call was retyped as a crime. **Police were sent. No ambulance.** To a patient with no pulse.

It fired on 3 of 5,000 transcripts — 0.06% of calls, and fatal every single time. **Every existing
test passed while this was live**, because none of them ever corrupted that particular letter.

`cue_safety.py` now scans every cue against real emergency vocabulary and fails the build if any
cue can be reached from a different word. It is the third bug of that exact class found in this
codebase. The lesson is not about thresholds: **a short cue is one keystroke away from a common
word, and the speech recogniser supplies the keystroke.**

---

## 5. What is honest, and what is not

Say this before she asks. It is a strength, not an apology.

**Severity scores ~0.77, and it could score 0.92 tomorrow.** On this benchmark, severity is almost
perfectly predicted by the caller's **emotion** — calm callers are labelled `medium`, panicking
ones `high`. Encoding that rule scores 0.92 in one line.

**It is refused, permanently.** It cashes out as *"a calm caller's crash is at most medium
severity"* — the system would triage patients on how panicked they sound, downgrading the composed
person reporting a serious accident. **The highest-accuracy version of this system is a more
dangerous system.**

Three of this benchmark's labels are broken, and they are documented rather than quietly exploited:

| label | what is wrong with it |
|---|---|
| `location` | The truth is six generic nouns ("shop", "highway"). Scoring well on it means confidently MIS-GEOCODING the ambulance. Asking the caller recovers it to ~0.90 — that is the honest number. |
| `severity` | Re-encodes the caller's emotion (above). |
| `victims` on crime | Labelled `victims=1` AND `police-only` — the complainant is counted but is not hurt. Honest dialogue cannot satisfy both. |

**The numbers come from a synthetic benchmark, not real calls.** Real ambulance logs and real call
audio are what stand between these figures and provable ones. That is the next piece of work, and
it needs data, not code.
