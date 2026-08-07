# Operator-selected caller language in the live call console

**Date:** 2026-08-03
**Status:** design approved, not yet implemented
**Touches:** `call-agent/console/static/index.html`, `call-agent/console/static/app.js`,
`call-agent/console/server.py`, `call-agent/console/session.py`,
`call-agent/console/console_test.py`, `docs/superpowers/specs/2026-08-02-live-call-console-design.md`

## The problem

`frontend/asr.py` transcribes with a `language` parameter, and the language it is told
decides the vocabulary the whole utterance is decoded through. The Streamlit app exposes
this as a radio ("Language you will speak", `streamlit_app.py:1553`) and passes
`language=` explicitly on both of its call sites (lines 1492 and 1590).

The console does not. `console/session.py:479` calls `asr.transcribe_wav(audio)` bare, so
the console runs on whatever `asr.UNSPECIFIED_LANGUAGE` happens to be — today detection,
or the `PSAP_ASR_LANGUAGE` environment override if someone set one. The operator has no
say, and no visibility into which of those two is in force.

Both directions of "wrong language" are documented in `asr.py` with measurements, and both
are bad in ways that do not announce themselves:

Forced Hindi on English audio (the console's own test sentence, Windows SAPI, 2.83 s of
audio, faster-whisper small/int8):

| setting | time | output |
|---|---|---|
| `language="hi"` | 78.5 s | `वह वह वह वह वह …` — a repetition loop |
| `language="hi"` | 69.3 s | `वो वो वो वो वो …` — the same loop again |
| `language=None` | 12.0 s | `There has been a car crash on Ring Road.` |

The temperature fallback cannot escape the loop; the 70–80 s is six re-decodes that each
loop again. So the wrong language costs the transcript *and* the memory budget `asr.py`
is fighting for, and the two faults compound.

Detection on code-switched Hinglish fails the other way, and is described at length in the
`LANGUAGES` note in `asr.py`: English proper nouns ("Rajeev Chowk", "scooty") can win the
language vote, and every Hindi word then returns as an English word that sounds vaguely
like it. That failure once typed a road accident with three injured as `crime`,
dispatching 2 police vehicles and zero ambulances.

Neither failure is one the console can fix by picking a better default. Only the person
listening to the caller knows which language is being spoken. Give them the control the
Streamlit app already has.

## What this is not

This does not change `asr.UNSPECIFIED_LANGUAGE`, `DEFAULT_LANGUAGE`, `LANGUAGES`, or the
judgement call recorded above them in `asr.py`. It does not change the Streamlit app. It
does not change `POST /api/text` — a typed turn is never transcribed, so language is
meaningless there. It adds no new HTTP endpoint.

## Design

### 1. The control

A `<select>` labelled **Caller's language** in `console/static/index.html`, inside the
existing `.mic-strip`, alongside the level meter and the typed-input fallback. Its options
are the three in `asr.LANGUAGES`.

It is enabled from page load — before a call starts, during a call, after it ends. It is
never disabled.

**Mid-call changes are allowed and take effect on the next utterance.** This is the
recovery path for both failures above: the first reply comes back as a repetition loop or
as garbled transliteration, the operator recognises what happened, switches, and the call
continues instead of being restarted with everything gathered so far thrown away.

A mid-call change appends a `system` note to the conversation stream — the same mechanism
barge-in already uses (`addNote('system', …)`). Without it the record would show two
transcripts of the same voice that look nothing alike and give no reason why.

### 2. Where the list lives

`asr.LANGUAGES` stays the only place the three languages are written down.

`server.py`'s `index()` already reads `static/index.html` from disk on every page load and
returns it as `HTMLResponse`. It gains one step: replace a marker inside the empty
`<select>` with `<option>` elements built from `asr.LANGUAGES`. Labels are HTML-escaped.

Each option's `value` is the language code. The entry whose `asr.LANGUAGES` value is `None`
renders as `value="auto"` — the wire token defined in §5 — so the list the server renders
and the values the server accepts are produced from one dict and cannot drift apart.

Rejected alternatives:

- **A new `GET /api/languages`.** Adds a fifth endpoint to a server whose test file states
  in writing that it makes "Exactly the four calls app.js makes, and nothing else"
  (`console_test.py:121`), and whose design doc lists four. Both would need correcting to
  buy an extra round-trip and a moment where the dropdown is empty.
- **Adding the list to `GET /api/health`.** No new endpoint and no extra fetch, since the
  page already calls health at boot — but health answers "are the dependencies ready", and
  a settings list is not a readiness fact. It would blur a contract that is currently
  clean and separately tested.

The cost of the chosen approach: opening `static/index.html` directly from disk, rather
than through the server, shows an empty dropdown. The page cannot do anything without the
server regardless, so this is not a real loss. `app.js` guards against a missing or empty
select anyway (see §4).

### 3. Which option is pre-selected

The option matching `asr.UNSPECIFIED_LANGUAGE` is marked `selected`, so the dropdown opens
on whatever the engine would have done if the console never sent anything — Auto-detect
normally, Hindi if `PSAP_ASR_LANGUAGE=hi` is set.

This was chosen over always-Auto-detect and always-Hindi:

- **Always Auto-detect** would display "Auto-detect" on a machine where the environment
  override actually pins Hindi. The control's whole purpose is to make the active language
  knowable; opening on a lie defeats it.
- **Always Hindi**, matching Streamlit's `DEFAULT_LANGUAGE`, would make the 78.5 s
  repetition loop the *default* experience for an English demo — including the console's
  own verification script.

If `PSAP_ASR_LANGUAGE` names a language that is not one of the three in `asr.LANGUAGES`
(say `fr`), that code is appended as one extra option, labelled with the code and its
origin, and pre-selected. This is the only case where the rendered list is not exactly
`asr.LANGUAGES`, and it exists for the same reason as the rest of this section: the
dropdown must not claim a language the engine is not using.

### 4. What the browser sends

`API.utterance` gains a third argument and appends `language` to the existing `FormData`,
so a recording upload carries `session_id`, `audio`, and `language`. `runTurn` reads the
current value of the select at the moment the utterance is posted — not at call start —
which is what makes a mid-call change apply to the next utterance without extra state.

If the select is absent or has no value, `app.js` appends nothing and the server falls
back to today's behaviour (§5). This keeps a page opened straight off disk, or served by a
future server that has not been updated, working rather than broken.

### 5. What the server does with it

`POST /api/utterance` gains `language: str | None = Form(None)`. Four cases:

| received | resolves to | why |
|---|---|---|
| absent, or empty string | `asr.UNSPECIFIED_LANGUAGE` | Identical to today. `console_test.py` and any other non-browser client are unaffected. |
| `"auto"` | `None` | Explicit detection. Deliberately beats `PSAP_ASR_LANGUAGE`: a person actively choosing outranks a setting someone left in the environment. |
| a code in `asr.LANGUAGES.values()` | that code | The normal path. |
| anything else | *rejected* | See below. |

`"auto"` is the wire token for `None` because a multipart form field is a string and has no
way to carry a null.

An unrecognised code returns `_failed_turn` naming the valid choices — never a 500, and the
call survives, which is what `_failed_turn` exists for and what `server.py` already promises
in writing. It is not silently coerced to detection: a silent fallback is exactly the class
of invisible failure the `asr.py` notes were written about.

The resolved value is passed to `run_turn`.

### 6. The turn handler

`session.py`'s `run_turn` gains a keyword argument:

```
def run_turn(sess, *, text=None, audio=None, language=asr.UNSPECIFIED_LANGUAGE)
```

and line 479 becomes `asr.transcribe_wav(audio, language=language).strip()`.

The default is the same value `transcribe_wav` itself defaults to, both snapshotted from
the module at import. A caller that omits `language` therefore gets byte-identical
behaviour to today's bare call — this is a widening, not a change.

## Verification

`.venv\Scripts\python.exe console\console_test.py --url http://localhost:8600`
(server first: `.venv\Scripts\python.exe -m uvicorn console.server:app --port 8600`)

The existing seven checks must pass unchanged. They send no language, so CHECK 7's English
audio still resolves to detection and still transcribes in ~12 s. **That is also why the
existing suite cannot prove this feature works** — it would pass identically against an
unmodified server. Two checks are added:

- **CHECK 8 — an explicit language reaches Whisper.** Posts the same synthesised English
  WAV with `language=en` and asserts the transcript matches what was spoken. Costs one real
  transcription (~12 s). Skipped, with a stated reason, when `/api/health` reports Whisper
  unavailable or Windows speech synthesis is missing — the same conditions CHECK 7 skips on.
- **CHECK 9 — a bad language is refused, and the call survives.** Posts a nonsense code and
  asserts the response is a turn carrying an explanatory `error`, not an HTTP failure, and
  that the session is still usable afterwards. Requires no model and no audio, so it runs
  everywhere and costs nothing.

Manual check, since the browser leg has no automated coverage: open the console, confirm
the dropdown is populated and pre-selected correctly, start a call, change the language
mid-call, and confirm the system note appears in the conversation stream.

## Documentation

`docs/superpowers/specs/2026-08-02-live-call-console-design.md:89` records the upload as
`multipart/form-data`: `session_id` (str), `audio` (WAV file, any sample rate) — which this
change makes incomplete. It gains the optional `language` field and the resolution table
from §5.
