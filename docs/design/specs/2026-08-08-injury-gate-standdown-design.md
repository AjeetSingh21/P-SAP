# Teaching the dispatcher to stand down

**Date:** 2026-08-08
**Status:** design approved, not yet implemented
**Touches:** `call-agent/frontend/extract_v2.py`, `call-agent/console/session.py`,
`call-agent/frontend/streamlit_app.py`, `call-agent/mtp2_eval/` (one new gate),
`PROJECT_STATUS.md`

## The measurement that started this

The stand-down test ran to completion on 8 August 2026 — 158 Bengaluru FIRs carrying IPC 279
(rash driving) and **none** of 337 / 338 / 304A. Nobody was hurt in any of them; 131 carry
`279 + 185 + 3(1) + 181` and are drunk-driving checkpoint stops.

| | |
|---|---|
| NO ambulance dispatched | **48/158 (30%)** |
| False positives | **110** — a crew rolled to a checkpoint |
| `injured` flag not set | **158/158 (100%)** |
| valid schema | 158/158 (100%) |

Every existing accuracy number in this project asks *does it recognise an emergency?* and
answers ~96%. This is the first measurement of the inverse, and a system that called
everything an emergency would have scored full marks on all the others.

## The mechanism, confirmed in code

`extract_v2.py:72` derives services from type:

```python
"accident": ["ambulance", "police"],
```

Then the gate, identically in two files — `console/session.py:171` and
`frontend/streamlit_app.py:311`:

```python
ambulance = n("ambulance", "ambulance" in services or itype == "medical" or hurt)
```

For any `accident`, `"ambulance" in services` is True and the `or` **short-circuits before
`hurt` is read**. The injury gate is unreachable for `accident`, `fire` and `medical`. It can
only ever withhold from `crime`.

The crosstab is perfectly deterministic — `type` alone decides, with zero exceptions:

```
                ambulance sent
type          False    True
accident          0     110
crime            48       0
```

`victims` is not the discriminator either: victims==0 records were sent an ambulance 37 times
and refused 17 times.

**The model is not what failed.** `injured` came back 0 on all 158. Extraction got the
safety-critical field right every time and the gate ignored it.

The comment directly above the gate says *"An ambulance goes where someone is HURT, not merely
where someone had something happen to them"* — describing behaviour the code implements for
one type in four.

## Why the obvious fix is dangerous

Adding `and hurt` for `accident` would take the headline to ~100% and be a serious
under-triage defect.

**`_injured` has no Kannada vocabulary.** Measured: `_INJURY_CUES` holds 60 entries — 25
Latin, 35 Devanagari, **0 Kannada**. On a Kannada call the detector cannot fire, so `injured`
is always false. Gating accidents on it would withhold an ambulance from *every* Kannada
accident, including fatal ones.

This repository has already had this failure once. Commit `c6940c2` — *"A stabbing in Hindi
reported no injury, so no ambulance went"* — was the same shape: English had "stabbed", Hindi
did not, and a stabbing victim got police and no ambulance. Doing it again in a third language
with the test corpus in hand would be worse than not fixing it.

**`_injured` cannot express "I don't know."** It returns `any(...)` — a plain `bool`. So
`False` conflates *"read the text, nobody is hurt"* with *"no vocabulary for this script"*.
The signal the gate would rely on is blind precisely where it was measured.

This is the constraint that shapes everything below: **the gate cannot be safely fixed without
first fixing the signal it reads.**

## Design

### 1. Tri-state `_injured`

```python
def _injured(transcript: str) -> bool | None:
    """True  — the caller reported someone hurt.
       False — we could read this text and nobody is hurt.
       None  — no injury vocabulary exists for this script; we cannot tell."""
```

`None` is returned when the caller speech's dominant script has no cue in `_INJURY_CUES`.
Script is determined by Unicode range over the caller's own words (`_caller_speech`), not the
operator's script — the operator's questions are not evidence, which the file already handles.

Callers writing romanised Hindi (Hinglish) are Latin script and remain covered by the 25 Latin
cues; this changes nothing for them.

### 2. The gate — one added conjunct, both files

```python
known_uninjured = (injured is False)      # we read it, found nothing, nothing negated
ambulance = n("ambulance", itype == "medical"
              or hurt
              or ("ambulance" in services and not known_uninjured))
```

`hurt` keeps its existing definition — `(victims > 0) if injured is None else bool(injured)` —
unchanged. The only new thing is that type-implies-ambulance no longer overrides *positive*
knowledge that nobody is hurt.

| case | today | after |
|---|---|---|
| accident, known uninjured | send | **withhold** |
| accident, cannot tell (Kannada today) | send | send |
| accident, injured reported | send | send |
| medical, anything | send | send |
| crime | unchanged | unchanged |

Both files must change together. `session.py`'s docstring already warns *"If the gates ever
change in `streamlit_app.py`, they must change here too"* — the mirroring is by hand and
nothing asserts the two agree. This design adds that assertion (§5).

### 3. Kannada cues, derived rather than translated

IPC sections are ground truth. `bengaluru_firs.csv` holds **500 FIRs: 116 carrying
337/338/304A** (someone was hurt) and **384 without**.

Find the Kannada terms that discriminate the two sets, fit on a training split, and report
**recall on a held-out set of injury FIRs**. Recall is the safety-critical metric: a missed
cue means `injured=False`, which now withholds an ambulance.

Translating the English list instead was rejected. An incorrect or non-colloquial translation
fails silently, in the under-triage direction, and nothing in the repo could detect it. Derived
cues have the further advantage of being the words that really appear in Bengaluru FIRs rather
than dictionary forms.

Precision matters less: a false injury cue merely sends an ambulance that was not needed, which
is the direction this system is already biased toward and the direction its comments say to
prefer.

### 4. The word-boundary infrastructure does not cover Kannada

Measured, and this must be fixed before any Kannada cue is added:

```python
_WORD_L = r"(?<![0-9A-Za-zऀ-ॿ])"      # ASCII + Devanagari (U+0900–U+097F) only
_WORD_R = r"(?![0-9A-Za-zऀ-ॿ])"
```

Kannada is U+0C80–U+0CFF and is absent, so for Kannada text every character reads as a
non-word character and the boundary is vacuous. Verified directly: the standalone negation
`ಇಲ್ಲ` matches trivially, while the ordinary suffixed form `ಗಾಯಗೊಂಡಿಲ್ಲ` ("not injured")
is **not** detected as a negation at all.

This is the third appearance of one bug family. `c6940c2` records the first two: `\bनहीं\b`
never matched because the anusvara is category `Mn` and not alphanumeric, so **Hindi negation
had never worked**; `question_planner` had the identical bug on "दो".

The fix is to extend both character classes to the Kannada block. Adding injury cues without
it would leave Kannada negation broken in both directions — "nobody is injured" readable as an
injury, and a real injury falsely negated.

Note `_starts_word` is already safe here: it uses `str.isalnum()` specifically because
Devanagari breaks `\w`, and a Kannada vowel sign is `Mn` and therefore not alnum, so short
cues anchor as intended. Only `_WORD_L`/`_WORD_R` need changing.

### 5. Testing

**A new gate, `standdown_gate_test.py`**, asserting the decision table above directly — fast,
no model, driving the real `_units_for`:

- accident + `injured=False` → **0 ambulances** (the 110 false positives)
- accident + `injured=None` → ≥1 ambulance (the Kannada safety property)
- accident + `injured=True` → ≥1
- medical + `injured=False` → ≥1 (medical always sends)
- crime + `injured=True` → ≥1 (the c6940c2 stabbing)
- crime + `injured=False` → 0 (phone snatching, unchanged)

**The cue self-match invariant.** Every entry in `_INJURY_CUES` must match a string that
contains it. A cue that cannot match itself is dead code, and this exact class of failure has
shipped three times in this repository. One loop over ~60 entries makes it impossible to
reintroduce silently.

**Gate parity.** `session.py` and `streamlit_app.py` must return identical unit counts for the
same incident. Assert it over the decision table rather than trusting the comment.

**Regression guards that must not move:** `pipeline_test.py`'s *"Stabbing — crime WITH a
casualty"* and *"Phone snatching, nobody hurt"*, and `hindi_call_test.py`, which encodes the
`c6940c2` stabbing. The full nine-gate suite must stay green.

**Re-run the stand-down test.** It resumes from a results file, so the existing 158 rows must
be moved aside first to force a clean measurement.

## What the number should do

The gate change alone moves **nothing** on the Kannada corpus — those records become `None`
(unknown) and still dispatch. The stand-down result only improves once derived cues let Kannada
resolve to `False`.

English and Hindi no-injury accidents stop dispatching immediately, but no current test
measures those, so that improvement is invisible until someone builds a corpus for it.

The honest expectation: 30% → high nineties **if** cue recall on held-out injury FIRs is high.
If recall is poor, the correct outcome is to ship the tri-state and the boundary fix, leave
Kannada resolving to `None`, and report that the stand-down number is unchanged — rather than
trade an under-triage risk for a better headline.

## What this deliberately does not do

- **It does not fix the casualty-count bug.** 18 of the 158 records (11%) report ≥10 victims —
  up to 53 — for single-vehicle checkpoint stops, and those alone account for 72 of the 181
  ambulances. That is an extraction defect, independent of this gate, and it deserves its own
  measurement rather than being bundled here.
- **It does not remove over-triage as a policy.** Where the system cannot tell, it still sends.
  The change is that "cannot tell" and "knows nobody is hurt" stop being the same state.
