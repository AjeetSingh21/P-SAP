# Live Call Console — design

**Date:** 2026-08-02
**Status:** approved, in implementation

## Purpose

A browser console for taking a live 112 call by voice, so the whole PSAP chain can be
exercised in real time by a person rather than only by the eval harness.

The operator speaks into the microphone. The agent listens, works out what it still does
not know, asks for it out loud, and keeps asking until every required fact has been
supplied — then dispatches. Every stage on screen is the real one the project already
uses; nothing is scripted or mocked.

## Why a separate console

The existing Streamlit app stays untouched and keeps working. Streamlit re-runs its whole
script on each interaction and sandboxes JavaScript, which fights both continuous
microphone capture and browser speech output. A small static page plus a thin server
gives direct control of both, and keeps the demo app's behaviour stable.

## Non-goals

- Replacing `frontend/streamlit_app.py`.
- Re-solving anything in the optimizer. The console reads its build artifacts, as
  `fleet_dispatcher` already does.
- Cloud speech. Listening is local Whisper; speaking is the browser's own voice. Nothing
  leaves the machine.

## Layout

```
call-agent/
  frontend/
    asr.py              NEW - Whisper transcription lifted out of streamlit_app.py
    streamlit_app.py    MODIFIED - imports asr.py instead of holding it inline
  console/
    server.py           NEW - FastAPI: static files + the four endpoints below
    session.py          NEW - per-call state and the turn pipeline
    console_test.py     NEW - drives the endpoints headlessly, asserts real outcomes
    static/
      index.html        NEW
      app.js            NEW - mic capture, silence detection, speech output, rendering
      styles.css        NEW
```

`asr.py` exists because the Whisper helpers currently sit inside a 1,872-line Streamlit
module that cannot be imported without launching the app. Both the app and the console
import the extracted module. This is the only change to existing code.

## Stage order for one turn

Identical to `mtp2_eval/pipeline_test.py`, which is the reference for "the real chain":

1. `asr.transcribe_wav` — caller audio to text (local Whisper)
2. `extract_v2.extract` — incident fields from the running transcript
3. `question_planner.next_slot` — the next missing fact, or `None`
4. `handoff.should_hand_off` — hand back to a human if it fires
5. when no slot remains: `dispatch_policy` (how many units) →
   `fleet_dispatcher` (which ambulance, base, hospital, does the 30-min chain close) →
   `prearrival` (hospital summary)

`question_planner` owns the "did the agent get everything" requirement. It tracks three
askable slots — `victims`, `location`, `hazards` — asks each at most once in that order,
and only accepts a location the geo-engine can actually route to and a victim count the
caller actually said. The console reports its state; it does not reimplement it.

## HTTP contract

This section is binding: the browser, the server and the test are built against it.

### `GET /` and `GET /static/<file>`
Serves `index.html` and the static assets.

### `GET /api/health`
```json
{ "whisper": true, "ollama": true, "optimizer": true, "policy": true, "detail": {} }
```
Each flag is checked live. `detail` maps any false flag to a human-readable reason.

### `POST /api/session`
Starts a call. No request body.
```json
{ "session_id": "8f3c...", "agent_says": "112, what is your emergency?" }
```

### `POST /api/utterance`
`multipart/form-data`: `session_id` (str), `audio` (WAV file, any sample rate).
Runs one full turn. Returns a **TurnResult**.

### `POST /api/text`
`application/json`: `{ "session_id": "...", "text": "..." }`.
Same turn pipeline with the transcription step skipped. Exists for the typed fallback
when a microphone is unavailable, and so the test can drive the logic without audio.
Returns a **TurnResult**.

### TurnResult

```json
{
  "session_id": "8f3c...",
  "transcript": "there has been a crash on ring road near karol bagh",
  "full_transcript": "...everything the caller has said so far...",
  "incident": {
    "type": "accident", "severity": "critical", "victims": "2",
    "location": "Ring Road", "hazards": ["traffic"],
    "services": ["ambulance", "police"]
  },
  "slots": {
    "victims":  { "known": true,  "asked": true,  "value": "2" },
    "location": { "known": false, "asked": true,  "value": "Ring Road" },
    "hazards":  { "known": false, "asked": false, "value": null }
  },
  "agent_says": "Where exactly is this? Give me a landmark or the area name.",
  "asked_slot": "location",
  "done": false,
  "handoff": { "triggered": false, "reason": null },
  "dispatch": null,
  "stages": [ { "name": "asr", "ms": 1240 }, { "name": "extract", "ms": 830 } ],
  "error": null
}
```

`done` is true once `question_planner.next_slot` returns `None`. On that turn `dispatch`
is populated and `agent_says` carries the closing line:

```json
"dispatch": {
  "available": true,
  "units": { "ambulance": 2, "police": 2 },
  "assignment": {
    "unit_id": "AMB-07", "base": "Base 12", "eta_min": 7.2,
    "hospital": "AIIMS Trauma", "chain_closes": true, "total_min": 26.4
  },
  "prearrival": "..."
}
```

When the optimizer's build artifacts are absent, `fleet_dispatcher.available()` is false;
`available` is then `false`, `assignment` is `null`, and `dispatch.reason` explains why.
**No placeholder ETAs are ever invented** — the existing module refuses to, and that
refusal must stay visible in the UI.

`error` is `null` on success, otherwise a plain-English string. A failed turn never
throws to the browser: the caller's words are preserved and the UI shows the problem.

## Browser behaviour

- **Continuous listening.** Web Audio analyser on the mic stream. Speech is detected by
  short-term energy over a noise floor sampled at start. An utterance ends after ~1.0s
  below threshold, then the clip is POSTed to `/api/utterance`.
- **Speaking.** `speechSynthesis` reads `agent_says`. The mic is gated off while the agent
  speaks so it cannot transcribe its own voice.
- **Barge-in.** Speech energy during playback cancels `speechSynthesis` and reopens the
  mic, as interrupting a human operator would.
- **Status pill.** `Listening → Transcribing → Thinking → Speaking`, driven by real state,
  because a turn takes seconds and silence must not look like a freeze.
- **Panels.** Conversation transcript; the five-field *Information gathered* checklist with
  the three askable slots showing known/missing; the pipeline stage strip with per-stage
  timings; and the dispatch card once `done`.

## Error handling

| Condition | Behaviour |
|---|---|
| Mic permission denied | Banner explaining it, plus the typed fallback |
| Whisper unavailable | `/api/health` false; console offers typed input instead |
| Ollama down | Banner naming it; `extract_v2` failure surfaces as `error` |
| Optimizer artifacts missing | Dispatch card states it; no invented numbers |
| Turn raises | `error` populated; transcript kept; call continues |

## Testing

`console_test.py` drives the running server over HTTP, exactly as the browser does:

1. `/api/health` reports each dependency.
2. A full call over `/api/text`: a deliberately incomplete opening line, then answers to
   whatever the agent asks. Asserts the agent **asks for the missing facts**, that the
   slots fill, that `done` becomes true, and that a dispatch is produced.
3. The agent never asks the same slot twice.
4. A location the geo-engine cannot route ("a shop") is re-asked rather than accepted.
5. The audio path: one `/api/utterance` call with a synthesised WAV, asserting the
   transcription round-trips. Reuses the speech synthesis approach in
   `mtp2_eval/pipeline_test.py`; skips with a clear message if unavailable.

Prints a pass/fail summary and exits non-zero on failure, matching the house style of
`stress_test.py` and `provenance_test.py`.

## Running it

```
call-agent\.venv\Scripts\python.exe -m uvicorn console.server:app --port 8600
```
Then open http://localhost:8600. `fastapi` and `uvicorn` are already installed in the
project virtualenv; no new dependency is introduced.
