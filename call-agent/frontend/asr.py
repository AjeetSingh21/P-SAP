"""Local speech-to-text — the caller's voice, turned into words, on this machine.

WHY THIS MODULE EXISTS
----------------------
This logic used to live inside `streamlit_app.py`, a 1,872-line module that calls
`st.set_page_config` at import time and pulls in pandas, altair and the whole backend.
Anything that wanted to transcribe a WAV had to drag all of that along. The live call
console needs exactly these four functions and none of the rest, so they were lifted out
verbatim. `streamlit_app.py` now imports them from here — there is ONE implementation,
and the app and the console cannot drift apart.

Nothing here imports Streamlit. Nothing here leaves the machine.

Public surface:

    available()            -> (bool, str)     can a speech backend be loaded, and which
    status()               -> (name|None, {backend: why_it_failed})
    load_model()           -> (backend_name, model)   cached for the process
    release_model()        -> None            hand the weights back to the OS
    set_low_memory_mode(b) -> None            release after every transcription
    forget_language()      -> None            drop the remembered language between calls
    decode_wav(bytes)      -> np.ndarray      16 kHz mono float32
    transcribe_wav(bytes)  -> str             a WAV, transcribed
    transcribe_any(bytes, filename) -> str    any audio format the backend can read
    is_junk_transcript(str)-> bool            Whisper's silence hallucinations


RUNNING IN ABOUT A GIGABYTE
---------------------------
The demo laptop has 7.4 GB of RAM total and Ollama holds Gemma resident at ~2.7 GB, which
leaves roughly 1 GB for everything else — and the live console has to transcribe INSIDE
that gap, immediately before handing the same turn to Gemma. Three measured decisions
below exist only because of that budget; each is commented where it is made:

  * one model instance process-wide, built and used under a lock  (`_MODEL_LOCK`)
  * bounded CTranslate2 threading and a bounded decode            (`_THREADS`, `_DECODE`)
  * optional release of the weights between turns                 (`set_low_memory_mode`)

Environment overrides, so none of this needs a code edit to retune on another machine:

    PSAP_ASR_MODEL     model size          (default "small")
    PSAP_ASR_THREADS   CTranslate2 threads (default 2)
    PSAP_ASR_BEAM      beam width          (default 1)
    PSAP_ASR_LANGUAGE  force a language    (default unset -> detect; "hi" to pin Hindi)
    PSAP_ASR_LANGUAGES languages detection may choose from (default "hi,en"; empty =
                       Whisper's own unrestricted pick, which is what this used to do)
    PSAP_ASR_PROMPT_HI Devanagari priming text for Hindi decodes ("" disables)
    PSAP_ASR_PROMPT_EN priming text for English decodes (default empty, deliberately —
                       see the note at `_PROMPTS` before switching it on)
    PSAP_ASR_LANG_STICKY_S      seconds a confident language choice carries to the next,
                       LESS confident, utterance of the same call (default 90; 0 = off)
    PSAP_ASR_LANG_CONFIDENCE    share of the two-way probability mass the winner must
                       hold to be believed on its own (default 0.70)
    PSAP_ASR_VAD_THRESHOLD      Silero speech threshold (default 0.5 — measured correct
                       on this recording set; read the note at `_VAD` first)
    PSAP_ASR_VAD_SILENCE_MS     Silero min_silence_duration_ms (default 2000)
    PSAP_ASR_VAD_PAD_MS         Silero speech_pad_ms          (default 400)
"""
from __future__ import annotations

import io
import os
import re
import threading
import time
import wave

import numpy as np

# The opt-in remote ear. Imported unconditionally because it is inert unless switched on:
# `enabled()` is false without PSAP_SARVAM_ASR, and every call then returns None.
import sarvam_asr

try:                                   # optional: only used to report memory honestly
    import psutil
except Exception:                      # noqa: BLE001
    psutil = None                      # type: ignore[assignment]

# --- Voice input: record -> local Whisper transcription (offline, no ffmpeg) --
# Two interchangeable backends, tried in order:
#
#   1. openai-whisper  — the original. It imports numba, and numba ships an
#      UNSIGNED _dispatcher .pyd. Windows Smart App Control (on by default on
#      fresh Windows 11) refuses to load unsigned binaries, so this dies with
#      "ImportError: DLL load failed ... An Application Control policy has
#      blocked this file" on machines where pip reported a clean install.
#   2. faster-whisper  — CTranslate2 based, no numba anywhere in the chain, and
#      it loads fine under Smart App Control. Same base.en weights, and it takes
#      the identical 16 kHz mono float32 array, so nothing downstream changes.
#
# The old check caught only ImportError and reported "not installed", which sent
# people off to re-run a pip install that had already succeeded. Distinguish
# "missing" from "installed but blocked" — they need completely different fixes.
# faster-whisper FIRST, and the reason is Hindi. Whisper `base` transcribes Indian
# speech badly enough to be unusable — "scooty aur gaadi bhid gaye, teen log ghayal"
# came back as "choper a kardi and x kuti bheda Gaye hai, teen law ghal". `small` is
# roughly 3x the parameters and much better on Indian languages, but at fp32 under
# openai-whisper it needs ~1 GB, and this laptop has 7.4 GB total with Gemma already
# holding 2.7 GB of it. CTranslate2 runs the SAME weights in int8 at well under half
# that, which is what makes the larger model affordable here at all — and it is faster
# on CPU, which the demo also needs.
_ASR_BACKENDS = ("faster-whisper", "openai-whisper")


def _probe_asr_backend(name: str):
    """(importable, reason_if_not) — never raises."""
    try:
        if name == "openai-whisper":
            import whisper  # noqa: F401
        else:
            from faster_whisper import WhisperModel  # noqa: F401
        return True, ""
    except Exception as exc:                      # ImportError, OSError, DLL blocks
        return False, f"{type(exc).__name__}: {exc}"


def status():
    """(usable_backend_or_None, {backend_name: why_it_failed})."""
    problems = {}
    for name in _ASR_BACKENDS:
        ok, why = _probe_asr_backend(name)
        if ok:
            return name, problems
        problems[name] = why
    return None, problems


def whisper_available() -> bool:
    return status()[0] is not None


def available() -> tuple[bool, str]:
    """Is speech recognition usable, and WHICH backend / why not.

    The reason is half the value. "Voice input is unavailable" sends someone to reinstall
    a package they already have; "faster-whisper: ImportError: DLL load failed … An
    Application Control policy has blocked this file" tells them to look at Windows
    Security instead. `/api/health` puts this string straight on the screen.
    """
    backend, problems = status()
    if backend:
        return True, backend
    return False, "; ".join(f"{k}: {v}" for k, v in problems.items()) or "no backend found"


# Loaded once per process. Whisper `small` takes seconds to load and hundreds of MB of
# RAM; a live console transcribes an utterance every few seconds and must not pay that
# each time. Streamlit wrapped this in @st.cache_resource for the same reason — the cache
# now lives here so every caller gets it, Streamlit or not.
_MODEL: tuple[str, object] | None = None

# ONE model, and one transcription at a time. `_MODEL is None -> build it` is a
# check-then-act race: two requests arriving together both saw None and both built a
# WhisperModel, so the machine briefly held TWO ~400 MB working sets and MKL failed to
# allocate inside whichever finished second. The lock closes the race, and it is held
# across `transcribe` too, not just the build — CTranslate2 is created here with
# num_workers=1, so concurrent decodes on one instance are not something to rely on, and
# two decodes in flight double the scratch memory at exactly the moment there is none.
# The console serialises turns anyway; this makes that a property of the code and not of
# how the caller happens to behave.
_MODEL_LOCK = threading.RLock()

# CTranslate2 spawns intra-op threads and MKL gives EACH of them its own scratch buffer,
# so the working set scales with the thread count. Left at 0 CTranslate2 takes every core
# — 8 here — and on a box with ~1 GB free that scratch is what `mkl_malloc: failed to
# allocate memory` was actually failing on. 2 threads is enough: a 2.8 s utterance decodes
# in single-digit seconds, and the box has other work to do.
_THREADS = int(os.environ.get("PSAP_ASR_THREADS", "2"))
_MODEL_SIZE = os.environ.get("PSAP_ASR_MODEL", "small")

# Below this much free RAM, loading is going to fail — say so before spending 60 s finding
# out. Measured: `small` at int8 peaks around 400 MB resident while decoding.
_MIN_FREE_BYTES = 320 * 1024 * 1024


def _free_bytes() -> int | None:
    if psutil is None:
        return None
    try:
        return int(psutil.virtual_memory().available)
    except Exception:                                          # noqa: BLE001
        return None


def _mb(n: int | None) -> str:
    return "unknown" if n is None else f"{n / 1024 / 1024:.0f} MB"


def _biggest_processes(n: int = 3) -> str:
    """Who is holding the memory — the operator needs a name, not a number."""
    if psutil is None:
        return ""
    try:
        rows = []
        for p in psutil.process_iter(["name", "memory_info"]):
            mi = p.info.get("memory_info")
            if mi:
                rows.append((mi.rss, p.info.get("name") or "?"))
        rows.sort(reverse=True)
        return ", ".join(f"{name} ({_mb(rss)})" for rss, name in rows[:n])
    except Exception:                                          # noqa: BLE001
        return ""


_OOM_MARKERS = ("mkl_malloc", "bad_alloc", "failed to allocate", "out of memory",
                "cannot allocate", "insufficient memory")


def _is_oom(exc: BaseException) -> bool:
    return isinstance(exc, MemoryError) or any(
        m in f"{exc}".lower() for m in _OOM_MARKERS)


def _out_of_memory_error(exc: BaseException) -> RuntimeError:
    """Turn a raw allocator failure into something an operator can act on.

    `RuntimeError: mkl_malloc: failed to allocate memory` names a library the operator has
    never heard of and suggests nothing to do about it. The console puts `error` straight
    on screen, so it has to say what ran out and what to close.
    """
    hogs = _biggest_processes()
    return RuntimeError(
        "Not enough free memory to run speech recognition on this machine. "
        f"Whisper {_MODEL_SIZE!r} needs about 400 MB and only {_mb(_free_bytes())} is free."
        + (f" Largest processes right now: {hogs}." if hogs else "")
        + " Free some memory and try again — closing the Streamlit app, or running "
          "'ollama stop' to unload the language model, releases the most. "
          "You can keep taking this call by typing what the caller says instead of "
          f"speaking it. (underlying error: {type(exc).__name__}: {exc})")


# The Streamlit app is long-lived and transcribes occasionally, so it keeps the model
# resident — that is what @st.cache_resource was for. The live console is the opposite: it
# transcribes, then immediately asks Gemma to extract, and Gemma wants 2.7 GB while
# Whisper's 400 MB is still sitting there doing nothing. `console/server.py` turns this on
# so the weights are handed back before the extract stage rather than after the call.
RELEASE_AFTER_TRANSCRIBE = False


def set_low_memory_mode(on: bool = True) -> None:
    """Release the Whisper weights after every transcription (costs a ~3 s reload)."""
    global RELEASE_AFTER_TRANSCRIBE
    RELEASE_AFTER_TRANSCRIBE = bool(on)


def release_model() -> None:
    """Drop the model and hand the memory back. Safe to call when nothing is loaded."""
    global _MODEL
    with _MODEL_LOCK:
        if _MODEL is None:
            return
        _MODEL = None
    import gc
    gc.collect()


def load_model():
    """(backend_name, model) — loaded on first use, then reused."""
    global _MODEL
    if _MODEL is not None:
        return _MODEL
    # SAY WHAT IS WRONG AND HOW TO FIX IT. Whisper lives in the project venv and not in a
    # system Python, so running this with the wrong interpreter raised a bare ModuleNotFoundError
    # five frames deep inside Streamlit's cache internals — a stack trace that names
    # `cache_utils.py` and never once mentions the venv. Anyone cloning this repo and running
    # `python pipeline_test.py` hit that wall with no idea what to do about it.
    backend, problems = status()
    if backend is None:
        raise RuntimeError(
            "No speech-recognition backend could be loaded.\n"
            "  You may be using a system Python instead of the project's virtual "
            "environment.\n"
            "  Use:  call-agent\\.venv\\Scripts\\python.exe  (Windows)\n"
            "        call-agent/.venv/bin/python             (macOS/Linux)\n"
            + "".join(f"  {k}: {v}\n" for k, v in problems.items())
        )
    # `base`, NOT `base.en`. The .en weights are English-ONLY, and this is a 112 agent
    # for India: real callers speak Hindi and code-switch constantly. Fed Hindi, the .en
    # model does not fail loudly — it forces the sounds into English words and returns
    # confident nonsense, which is the worst failure mode available, because the
    # transcript looks fine and the incident is wrong.
    #
    # pipeline_test.py already assumed this. Its note says Hinglish enters as text
    # because "Whisper is multilingual; an en-US TTS is not" — true of `base`, false of
    # the `base.en` that was actually loaded here. The code contradicted its own test's
    # stated reasoning.
    #
    # Same parameter count as base.en, so no extra memory on a 7.4 GB laptop. Language is
    # deliberately NOT pinned to Hindi: a 112 line takes both languages, often in one
    # sentence, and Whisper's own detection is what handles that. Accuracy on Hindi at
    # this size is moderate — good enough to demo, not good enough to claim a number on
    # without measuring against real audio, which this repo does not have.
    with _MODEL_LOCK:
        if _MODEL is not None:                 # built while we waited for the lock
            return _MODEL

        free = _free_bytes()
        if free is not None and free < _MIN_FREE_BYTES:
            raise _out_of_memory_error(
                MemoryError(f"only {_mb(free)} free, need at least "
                            f"{_mb(_MIN_FREE_BYTES)} to load"))

        try:
            if backend == "openai-whisper":
                import whisper
                # fp32 fallback: `small` needs ~1 GB here, so drop to `base` rather than
                # exhaust a 7.4 GB machine. Quality suffers; running at all matters more.
                _MODEL = (backend, whisper.load_model("base"))
                return _MODEL
            from faster_whisper import WhisperModel
            # int8 on CPU: no GPU on the demo machines, and quantisation costs little on
            # 112-call audio while roughly halving what `small` would otherwise need.
            #
            # cpu_threads/num_workers are pinned rather than left at their defaults; see
            # `_THREADS` above for why an unbounded thread count is what exhausted MKL.
            _MODEL = (backend, WhisperModel(
                _MODEL_SIZE, device="cpu", compute_type="int8",
                cpu_threads=_THREADS, num_workers=1))
            return _MODEL
        except Exception as exc:                               # noqa: BLE001
            _MODEL = None
            if _is_oom(exc):
                raise _out_of_memory_error(exc) from exc
            raise


def decode_wav(wav_bytes: bytes) -> np.ndarray:
    """Decode a WAV (from st.audio_input, or the browser's MediaRecorder) to a
    16 kHz mono float32 array — directly, so Whisper needs no ffmpeg."""
    with wave.open(io.BytesIO(wav_bytes), "rb") as w:
        sr, n, ch, sw = w.getframerate(), w.getnframes(), w.getnchannels(), w.getsampwidth()
        raw = w.readframes(n)
    dtype = {1: np.uint8, 2: np.int16, 4: np.int32}[sw]
    a = np.frombuffer(raw, dtype=dtype).astype(np.float32)
    if ch > 1:
        a = a.reshape(-1, ch).mean(axis=1)
    a /= float(np.iinfo(dtype).max if sw != 1 else 128)
    if sr != 16000:
        idx = np.linspace(0, len(a) - 1, int(len(a) * 16000 / sr))
        a = np.interp(idx, np.arange(len(a)), a).astype(np.float32)
    return a


# WHY THE LANGUAGE HAS TO BE SELECTABLE, AND NOT LEFT TO AUTO-DETECT.
#
# A real Delhi 112 call is code-switched — "bhaiya Rajeev Chowk pe ek scooty aur gaadi
# bhid gaye hain, teen log ghayal hain" carries English proper nouns and loanwords
# ("scooty", "Chowk") inside Hindi grammar. Whisper detects the language from the first
# seconds, so those English fragments can win the vote, and once it has decided on
# English it decodes the WHOLE utterance through an English vocabulary.
#
# It does not then fail visibly. It returns fluent nonsense:
#
#     said:  bhaiya Rajeev Chowk pe ek scooty aur gaadi bhid gaye, teen log ghayal hain
#     got:   bell rajefe chattshuplr hike snootor garbi biddhaeablack indian bloog la flo
#
# "rajefe" is Rajeev, "snootor" is "scooty aur", "garbi" is gaadi, "bloog" is log — the
# acoustics were heard correctly and then written in the wrong alphabet. Downstream, that
# transcript typed a road accident with three injured as `crime`, dispatching 2 police
# vehicles and ZERO ambulances.
#
# Naming the language up front skips the vote. Hindi is the default because this is a 112
# agent for India and Hindi is what callers speak; English stays one click away.
LANGUAGES = {
    "🇮🇳 Hindi / Hinglish": "hi",
    "🇬🇧 English": "en",
    "🌐 Auto-detect": None,
}

DEFAULT_LANGUAGE = "hi"

# ...AND WHY THE CALLER THAT NAMES NOTHING NOW GETS DETECTION ANYWAY.
#
# Everything above is still true, and the Streamlit picker still opens on Hindi — it
# passes `language=` explicitly on both of its call sites, so none of this changes it.
# What changed is the default used when a caller names NO language, which in practice is
# only the live console (`console/session.py` calls `transcribe_wav(audio)` bare).
#
# Pinning `hi` has a symmetric failure the note above does not cover, and it is worse.
# Fed ENGLISH audio, the Hindi-forced decoder does not merely transliterate — it falls
# into a repetition loop it cannot leave. Measured on this machine, on the console's own
# test sentence ("There has been a car crash on Ring Road", Windows SAPI, 2.83 s):
#
#     language="hi"   78.5 s  ->  'वह वह वह वह वह वह वह वह वह वह वह वह वह वह ...'
#     language="hi"   69.3 s  ->  'वो वो वो वो वो वो वो वो वो वो वो वो वो वो ...'
#     language=None   12.0 s  ->  'There has been a car crash on Ring Road.'
#
# The temperature fallback cannot rescue it — that is what the 70-80 s is being spent on,
# six full re-decodes that each loop again. So pinning the wrong language costs both the
# transcript AND the memory budget this module is fighting for, and the two faults
# compound: the longest decodes are the ones that were running when MKL ran out.
#
# Detection is not free of the risk in the note above — a Hinglish sentence can still be
# voted English. But that failure degrades (garbled words), and this one does not
# (no transcript at all, after 80 s). An operator who knows the caller's language can
# still pin it, without a code change:  set PSAP_ASR_LANGUAGE=hi
#
# THIS IS A JUDGEMENT CALL ON A TRADE-OFF, NOT A BUG FIX. If Hindi callers matter more
# than the English test, change the line below back to DEFAULT_LANGUAGE.
UNSPECIFIED_LANGUAGE = os.environ.get("PSAP_ASR_LANGUAGE") or None


# ...AND WHY "DETECT" NOW MEANS "DETECT, OUT OF TWO", NOT "OUT OF NINETY-NINE".
#
# The note above frames the choice as Hindi-vs-English. Measured on this machine, that is
# not the choice Whisper was actually making. Its language head ranks all 99 languages it
# knows, and on Indian-accented speech — the only kind this console ever hears — the winner
# is regularly a language nobody in the room is speaking. Seventeen real recordings from
# `text-analyzer/recording/`, all Indian-accented ENGLISH, run through this module's own
# detector (`.venv\Scripts\python.exe`, `small` int8):
#
#     file                      Whisper picks     p       p(en)    p(hi)
#     user_20250919_111442      nn (Nynorsk)      0.252   0.2264   0.0009
#     user_20250919_114005      ro (Romanian)     0.206   0.1233   0.0355
#     user_20250919_113535      te (Telugu)       0.792   0.0631   0.0149
#     user_20250918_164316      bn (Bengali)      0.339   0.1558   0.0250
#
# Four of seventeen — and the detector is not merely wrong, it is CONFIDENT (Telugu at
# 0.79). Once it commits, the decoder writes the whole utterance in a script that cannot
# represent the sounds, and what comes back is not a bad transcript but a collapse:
#
#     user_20250919_111442  ->  'Укосную реабилитацию.'          (Russian)
#     user_20250919_113535  ->  'మారారారారినిందిందింది…'          (Telugu, 29 s)
#     user_20250918_164316  ->  'ಈ ಈ ಈ ಈ ಈ …'  74 tokens        (Kannada, 31 s)
#
# Those are the very transcripts `junk_guard_test.py` is built out of. The guard was
# written to catch this AFTER it happens; the cheaper fix is not to enter the wrong
# language in the first place. This console dispatches ambulances in Delhi. Kannada,
# Telugu, Nynorsk and Romanian are not outcomes it should be able to reach at all.
#
# So detection still happens — nothing is pinned, and the failure the note above describes
# is not being reintroduced — but the vote is taken over the languages a 112 caller here
# actually speaks. On all seventeen files the restricted winner is `en`, and it wins by
# between 3.5x and 340x (p(en)/p(hi), lowest on user_20250919_114005 at 0.1233 vs 0.0355).
# That margin is the measured reason this is safe for the English test: constraining the
# field CANNOT tip an English clip into the Hindi repetition loop documented above,
# because on real English audio `hi` never comes close to winning.
#
# Set PSAP_ASR_LANGUAGES="" to get the old unrestricted behaviour back, or widen it
# ("hi,en,bn,ta") on a console serving a different part of the country.
_ALLOWED_LANGUAGES = tuple(
    x.strip() for x in os.environ.get("PSAP_ASR_LANGUAGES", "hi,en").split(",") if x.strip())

# WHAT COUNTS AS A CONFIDENT CHOICE, AND WHAT HAPPENS WHEN IT IS NOT ONE.
#
# Between two candidates the honest number is the share of the probability mass the winner
# holds, p(win) / (p(win) + p(lose)). On the seventeen English recordings that share is
# 0.776 at worst, 0.81 or better on every other file, and above 0.9 on twelve of the
# seventeen — so English clears a 0.70 bar every time and the fallback below never fires
# on them. That is the point of the number: it is set just under where measurement says
# real speech sits, so the fallback only engages on the case it is actually for.
#
# That case is the short answer. The agent asks "how many people are hurt?" and the caller
# says "दो" — 0.8 seconds, one syllable. There is not enough signal in that for a 99-way
# (or even 2-way) language vote, and a coin-flip that lands on English turns "दो" into
# "do" and loses the casualty count. When the vote is that close, the better evidence is
# what this same caller was speaking ten seconds ago, so a CONFIDENT choice is remembered
# and reused for the unconfident ones that follow it.
#
# Bounded deliberately: the memory expires (a console process outlives many calls, and the
# next caller may not share a language), and it is only ever consulted when this
# utterance's own detection failed to clear the bar. It never overrides a confident vote.
#
# NOT MEASURED, AND SAID PLAINLY: there is no Hindi audio and no Hindi TTS voice on this
# machine, so the benefit above is reasoned, not observed. What IS measured is the cost —
# on the English regression set this path never triggers, so it cannot regress it.
_LANG_CONFIDENT = float(os.environ.get("PSAP_ASR_LANG_CONFIDENCE", "0.70"))
_LANG_STICKY_S = float(os.environ.get("PSAP_ASR_LANG_STICKY_S", "90"))
_LAST_LANGUAGE: tuple[str, float] | None = None      # (language, monotonic timestamp)


def forget_language() -> None:
    """Drop the remembered language. Call between calls if a process serves many."""
    global _LAST_LANGUAGE
    _LAST_LANGUAGE = None


def _choose_language(model, audio: np.ndarray) -> str | None:
    """Detect, but only among the languages this console can act on.

    Returns None if the restriction is switched off, which hands the decision back to
    faster-whisper exactly as before.
    """
    global _LAST_LANGUAGE
    if not _ALLOWED_LANGUAGES:
        return None
    try:
        # vad_filter here for the same reason `transcribe` uses it: the vote should be
        # taken on the speech, not on the room tone in front of it.
        #
        # A VadOptions, NOT the plain dict `transcribe` accepts. `detect_language` hands
        # `vad_parameters` straight to `get_speech_timestamps`, which reads it with
        # attribute access, while `transcribe` converts a dict for you first. Passing the
        # same dict to both raises AttributeError in here only — and because this function
        # is deliberately non-fatal, that turned into a SILENT fall back to unrestricted
        # detection. It cost a benchmark run to notice: the Russian collapse below was
        # still there after the fix that was supposed to remove it.
        from faster_whisper.vad import VadOptions
        _lang, _prob, all_probs = model.detect_language(
            audio=audio, vad_filter=True, vad_parameters=VadOptions(**_VAD))
    except Exception:                                          # noqa: BLE001
        # Never fail a call over the language vote — an unrestricted decode is a worse
        # transcript, but a raised exception here is no transcript at all.
        return None
    probs = dict(all_probs)
    ranked = sorted(_ALLOWED_LANGUAGES, key=lambda c: probs.get(c, 0.0), reverse=True)
    best = ranked[0]
    top = probs.get(best, 0.0)
    runner = probs.get(ranked[1], 0.0) if len(ranked) > 1 else 0.0
    share = top / (top + runner) if (top + runner) > 0 else 0.0

    now = time.monotonic()
    if share >= _LANG_CONFIDENT or len(ranked) == 1:
        _LAST_LANGUAGE = (best, now)
        return best
    if _LAST_LANGUAGE and _LANG_STICKY_S > 0 and now - _LAST_LANGUAGE[1] <= _LANG_STICKY_S:
        # Too close to call on this clip — keep the language the call is already in, and
        # let it age from here so a long call does not run on a very old decision.
        _LAST_LANGUAGE = (_LAST_LANGUAGE[0], now)
        return _LAST_LANGUAGE[0]
    _LAST_LANGUAGE = (best, now)
    return best


# PRIMING THE DECODER WITH THE WORDS IT IS ABOUT TO HEAR.
#
# `initial_prompt` is prepended as context the decoder conditions on but does not emit. It
# adds no weights and no scratch buffers — only a short token prefix — which is why it is
# the one accuracy lever this module can afford at all. For Hindi it does two jobs: it fixes
# the SCRIPT (Devanagari, not a romanisation and not Urdu's Nastaliq), and it puts the
# handful of words a 112 call is actually made of — एक्सीडेंट, टक्कर, घायल, खून, आग,
# एम्बुलेंस, पुलिस, पता — into the decoder's recent context, where they are far likelier
# to be chosen over acoustically similar everyday words.
#
# HONESTY ABOUT WHAT THIS IS: for Hindi it is UNMEASURED on this machine. There is no
# Hindi audio in this repo and no Hindi voice installed to synthesise any — the only SAPI
# voices here are Microsoft David and Zira, both en-US — so the paragraph above is the
# documented behaviour of the parameter plus the vocabulary this console needs, NOT a
# result. It is included because it is the standard remedy for exactly this complaint, it
# is free, and it is one environment variable away from being switched off.
#
# WHAT A PROMPT DOES WAS MEASURED IN ENGLISH, AND IT CUTS BOTH WAYS. The same twelve
# recordings, decoded with and without an English emergency-vocabulary prompt. It fixes
# real mishearings — exactly the effect Hindi is being given it for:
#
#     'A call collided with another call'  ->  'A car collided with another car.'
#     'I think there is a firehatch out'   ->  'I think there is a fire hazard.'
#     'All collated with it for 5%, 2%     ->  'All collided with a scooter. Two persons
#      endure and 1% die on spot.'              injured and one person died on spot.'
#
# And on audio it cannot make out, it says the prompt back — as fluent, ordinary speech:
#
#     'if they fire involved in the car.'  ->  'The ambulance is defied and involved in
#                                               the car.'
#     'Hope you all enjoyed.'              ->  'Two people injured.'
#
# THAT last one is why PSAP_ASR_PROMPT_EN defaults to empty. "Two people injured" is not
# junk by any test in this module — it is a clean, plausible casualty report, and the
# extractor will read it as one, fill the victims slot and roll an ambulance on it. A
# garbled transcript makes the agent ask again; a hallucinated one does not. English is
# already good enough here (10 of 12) that trading that away buys little, so it keeps the
# unprompted behaviour it had. Hindi is not good enough, which is the whole asymmetry.
#
# THE PROMPT BELOW IS SHAPED BY THAT MEASUREMENT. It is a vocabulary list, not a sentence,
# and it deliberately contains NO number, NO casualty claim and NO place name — because
# whatever a prompt contains is what it can put in the caller's mouth. An earlier draft
# ended "दो लोग घायल हैं … पता लाजपत नगर" and had to be cut: bleeding a count into the
# victims slot is bad, and bleeding "Lajpat Nagar" into the LOCATION slot would dispatch
# an ambulance to an address nobody named. Bled, this one produces a list of nouns — wrong,
# obviously wrong, and not mistakable for an answer.
_PROMPT_HI = os.environ.get(
    "PSAP_ASR_PROMPT_HI",
    "आपातकालीन सेवा। एक्सीडेंट, टक्कर, घायल, खून, आग, धुआँ, एम्बुलेंस, पुलिस, "
    "फायर ब्रिगेड, अस्पताल, सड़क, गाड़ी, स्कूटी, ट्रक, पता, जल्दी, बचाओ।")
_PROMPT_EN = os.environ.get("PSAP_ASR_PROMPT_EN", "")
_PROMPTS = {"hi": _PROMPT_HI, "en": _PROMPT_EN}


# Decoding settings, chosen against the ~1 GB budget rather than left at library defaults.
# faster-whisper defaults to beam_size=5 with a six-step temperature fallback
# ([0.0 ... 1.0]), which is up to six beam-5 decodes of the same clip. On this machine
# that is 131 s for 2.83 s of audio — 46x real time — and it is the single biggest reason
# the console appeared to hang for a minute before failing.
#
#   beam_size=1                 greedy. 131 s -> 12 s. A REAL QUALITY TRADE-OFF: beam
#                               search finds better transcripts. Raise PSAP_ASR_BEAM if
#                               the machine ever has the memory for it.
#   temperature=(0.0, 0.2)      one fallback, not five. The fallback exists to escape
#                               degenerate repetition, and dropping it entirely leaves no
#                               escape at all — but steps three to six never once helped
#                               in measurement and cost ~15 s each.
#   vad_filter=True             skip silence rather than decode it. Cheaper, and it is
#                               also what stops Whisper inventing "Thank you." out of
#                               room tone (see `is_junk_transcript`).
#   condition_on_previous_text  off: a repetition loop otherwise feeds itself.
#
# The VAD parameters are now written out rather than left implicit, because the language
# vote above has to be taken on the SAME audio the decode sees or the two can disagree
# about where the speech is. The VALUES are Silero's own defaults, restated and not
# retuned, and that is a measured decision rather than an untouched one.
#
# "OVER-AGGRESSIVE VAD CLIPS SHORT ANSWERS" WAS THE OBVIOUS SUSPECT, AND IT IS INNOCENT.
# It matters enormously if true — the answer to "how many are hurt?" is one word, "दो" —
# so it was checked directly against the recordings that come back EMPTY. Silero at each
# threshold, against the clip's actual level:
#
#     clip                  dur    rms      th 0.5      th 0.35     th 0.2
#     user_20250919_113928  1.28s  0.0359   1seg 1.28s  1seg 1.28s  1seg 1.28s
#     user_20250919_111735  1.86s  0.1184   1seg 1.86s  1seg 1.86s  1seg 1.86s
#     user_20250919_114005  1.98s  0.0572   1seg 1.98s  1seg 1.98s  1seg 1.98s
#     user_20250919_111225  1.02s  0.0039   0seg        0seg        1seg 0.43s
#     user_20250919_124528  1.02s  0.0000   0seg        0seg        0seg
#
# Real short utterances are kept WHOLE — one segment covering the entire clip, nothing
# trimmed off either end, at the default threshold. The clips that return empty return
# empty because they are silence: rms 0.0039 down to a literal 0.0000. Whisper fed those
# same clips with vad_filter=False answers "Thank you." — it does not fail on silence, it
# invents. So loosening the threshold would not recover a syllable of real speech; it
# would only start admitting room tone, and every clip it admitted would come back as a
# hallucination that reads like a caller. Left alone, deliberately.
#
# Still exposed, because the demo room's noise floor is not this laptop's: if genuinely
# quiet speech starts coming back empty, PSAP_ASR_VAD_THRESHOLD is the dial — but check
# the clip's rms before reaching for it.
_VAD = dict(
    threshold=float(os.environ.get("PSAP_ASR_VAD_THRESHOLD", "0.5")),
    min_silence_duration_ms=int(os.environ.get("PSAP_ASR_VAD_SILENCE_MS", "2000")),
    speech_pad_ms=int(os.environ.get("PSAP_ASR_VAD_PAD_MS", "400")),
)

_DECODE = dict(
    beam_size=int(os.environ.get("PSAP_ASR_BEAM", "1")),
    temperature=[0.0, 0.2],
    vad_filter=True,
    vad_parameters=_VAD,
    condition_on_previous_text=False,
)


def _transcribe(source, language) -> str:
    """Run one decode, translating allocator failures into English.

    Load, decode and release all happen under one lock, so at no point can this process
    hold two sets of Whisper weights. Loading outside the lock was not enough: a second
    request could load while the first was mid-decode, and 2 x 400 MB is the whole budget.
    Transcriptions therefore serialise, which on a 1 GB box is the point, not a cost.
    """
    with _MODEL_LOCK:
        try:
            backend, model = load_model()
            if backend == "openai-whisper":
                if not isinstance(source, np.ndarray):
                    raise RuntimeError(
                        "The active backend (openai-whisper) cannot read this audio "
                        "without ffmpeg. Upload a .wav instead.")
                return model.transcribe(source, fp16=False,
                                        language=language)["text"].strip()
            # An array, whatever arrived. `transcribe_any` hands us a file object, and the
            # language vote below needs samples, not a container — so decode it here
            # exactly as faster-whisper would have decoded it a moment later anyway. Same
            # PyAV call, same 16 kHz mono; nothing is read twice.
            if not isinstance(source, np.ndarray):
                from faster_whisper.audio import decode_audio
                source = decode_audio(source, sampling_rate=16000)

            # Nobody named a language, so choose one — out of the two this console can act
            # on, not out of ninety-nine. See `_ALLOWED_LANGUAGES`.
            #
            # WHAT THIS COSTS: nothing, and that was not the expected answer. Detecting
            # here means an encoder pass this module runs itself — but `transcribe` below
            # is then handed an explicit language and skips the detection pass it used to
            # run, so the two very nearly cancel. Twelve real recordings, both configs
            # back to back in ONE process so machine load cannot flatter either:
            #
            #     unrestricted detect (before)   93.9 s
            #     restricted to {hi, en}         84.2 s
            #
            # Restricting came out ~10% FASTER, because a decode in the wrong language is
            # a LONG decode — user_20250919_111442 spent 13.4 s producing Russian and
            # 8.3 s producing English. Peak RSS was 1074 MB against 1076 MB: unchanged.
            #
            # Measured across separate processes earlier the same evening it looked like a
            # 15 s REGRESSION, which is what free RAM drifting between two runs does to a
            # benchmark on this box. The single-process number above is the honest one;
            # treat any per-turn figure from this machine as +/- a couple of seconds.
            #
            # PSAP_ASR_LANGUAGES="" returns the old unrestricted behaviour exactly.
            if language is None:
                language = _choose_language(model, source)
            if language is None:
                language = _choose_language(model, source)

            # Prime the decoder with the script and the vocabulary of a 112 call. Hindi
            # only, by default — see `_PROMPTS` for why English is deliberately left
            # unprompted, and for what about that choice is measured and what is not.
            prompt = _PROMPTS.get(language or "") or None

            # faster-whisper streams segments instead of returning one dict
            segments, _info = model.transcribe(source, language=language,
                                               initial_prompt=prompt, **_DECODE)
            return "".join(seg.text for seg in segments).strip()
        except Exception as exc:                               # noqa: BLE001
            if _is_oom(exc):
                # Half-built scratch is worth more to the next turn than to this one.
                release_model()
                raise _out_of_memory_error(exc) from exc
            raise
        finally:
            if RELEASE_AFTER_TRANSCRIBE:
                release_model()


def transcribe_wav(wav_bytes: bytes, language: str | None = UNSPECIFIED_LANGUAGE) -> str:
    """Transcribe a WAV recorded by st.audio_input or posted by the console.

    SARVAM FIRST WHEN IT IS SWITCHED ON, WHISPER ALWAYS OTHERWISE. `small` is the largest
    Whisper this machine can hold beside Gemma and it mishears Hindi badly enough to break
    dispatch — "दो लोग घायल हैं" came back "तो लोग गायल है", and one consonant is the whole
    number. See `sarvam_asr` for the measurements and for what leaves the machine.

    `sarvam_asr.transcribe` returns None for every failure and whenever it is switched off,
    which is the ordinary case — so this falls through to the local model without a branch
    for it. A caller never loses their dispatch to a third-party API.
    """
    remote = sarvam_asr.transcribe(wav_bytes)
    if remote is not None:
        return remote
    return _transcribe(decode_wav(wav_bytes), language)


# Uploading a file is the portable path. st.audio_input needs getUserMedia, which
# the browser can refuse for reasons the app cannot see or fix — a denied
# permission, a locked-down profile, no input device — and all the user gets is
# the widget's own "An error has occurred, please try again." A file upload needs
# no permission and no microphone, so the live-voice demo still works anywhere.
AUDIO_UPLOAD_TYPES = ["wav", "mp3", "m4a", "ogg", "flac", "webm", "mp4"]


def transcribe_any(file_bytes: bytes, filename: str = "recording.wav",
                   language: str | None = UNSPECIFIED_LANGUAGE) -> str:
    """Transcribe recorded OR uploaded audio, in whatever format it arrived."""
    # `status()` only probes whether the backend imports; picking the code path below does
    # not need the weights, and loading 400 MB just to read a name is what this module is
    # trying to stop doing.
    backend = status()[0]
    if backend == "faster-whisper":
        # PyAV ships with faster-whisper and decodes every format above
        # in-process, so no ffmpeg has to be on PATH.
        return _transcribe(io.BytesIO(file_bytes), language)
    # openai-whisper shells out to ffmpeg for anything it has not already been
    # handed as an array, so here only WAV (which we decode ourselves) is safe.
    if filename.lower().endswith(".wav"):
        return transcribe_wav(file_bytes, language=language)
    raise RuntimeError(
        f"The active backend (openai-whisper) needs ffmpeg to read {filename!r}. "
        "Upload a .wav instead, or install the other backend:\n"
        "  .venv\\Scripts\\python.exe -m pip install faster-whisper")


# Whisper does not return nothing when it cannot parse audio — it returns something
# fluent. These are the phrases it invents, and they come from its training data: it was
# trained on subtitles, so silence and noise decode into the things people say at the
# start and end of videos. On a live call the operator said one sentence in Hindi and got
# back "Good evening, everyone." and "in the name of the Lord." — and because both are
# more than three words long they cleared the length floor, were accepted as answers, and
# ONE OF THEM WAS RECORDED AS THE CALLER'S LOCATION. The console then dispatched an
# ambulance to it.
#
# Matched after lowercasing and stripping trailing punctuation, so "Good evening,
# everyone." and "good evening everyone" are the same entry.
_JUNK_TRANSCRIPTS = {
    "you", "thank you", "thanks", "thanks for watching", "bye",
    "the", "uh", "um", ".", "so",
    # observed on this machine, from this console, on real caller audio
    "good evening, everyone", "good evening everyone",
    "in the name of the lord", "i'll be right back", "ill be right back",
    "we'll cross over every six months", "in no current",
    # the rest of Whisper's subtitle-tail repertoire
    "thanks for watching!", "thank you for watching", "please subscribe",
    "like and subscribe", "see you next time", "see you in the next video",
    "subtitles by the amara.org community", "amara.org", "www.mooji.org",
    "transcription by castingwords", "subs by www.zeoranger.co.uk",
    "okay", "ok", "hmm", "mm", "yeah", "oh", "hello", "hi",
    "music", "applause", "laughter", "silence",
    "[music]", "[applause]", "(music)", "(applause)",
}


def _is_repetition_loop(words: list[str]) -> bool:
    """True for 'वो वो वो वो वो …' — a decoder that got stuck, not a caller.

    Whisper's other failure mode, and the one the word-count test above sails straight
    past: a degenerate decode emits one short token forever. It is long, so it looks like
    speech; it is uniform, so it is not. Sending it downstream is worse than sending
    nothing, because the extractor reads it as an answer and the agent moves on.

    THREE TESTS, BECAUSE THE FIRST ONE ALONE LET A REAL COLLAPSE THROUGH
    -------------------------------------------------------------------
    The distinct-token ratio below was the whole rule, and it is fooled by any real speech
    in front of the collapse. This console produced, from a real recording:

        तो बज़़ा निर विटोर्या विटोर्या विटोर्या …            (twenty times)

    Twenty-four words, five of them distinct, against a threshold of max(2, 24 // 8) = 3.
    So it was declared speech, the extractor read it as the caller's answer, the slot was
    marked filled and the agent asked its NEXT question — having understood nothing. Four
    ordinary words at the front were enough to hide it.

    A ratio cannot see that, because it measures the whole transcript at once. What gives
    a stuck decoder away is local: the same token twenty times in a row, and one token
    owning most of the line. Hence the run-length and dominance tests.

    Deliberately NOT tuned any tighter than this. A caller repeating themselves under
    stress ("help me, help me, help me") is real speech, and refusing it tells someone in
    an emergency they were not heard. Six identical tokens BACK TO BACK, or one token
    owning three fifths of a long transcript, is a machine — people do not talk that way.
    """
    if len(words) < 6:
        return False

    # 1. Near-uniform vocabulary. The original test; catches a clean collapse with no
    #    preamble, e.g. the 74 identical tokens one of these recordings produced.
    if len(set(words)) <= max(2, len(words) // 8):
        return True

    # 2. A long unbroken run of one token — what a collapse looks like from close up,
    #    whatever was said before it started.
    longest = run = 1
    for prev, nxt in zip(words, words[1:]):
        run = run + 1 if prev == nxt else 1
        if run > longest:
            longest = run
    if longest >= 6:
        return True

    # 3. One token owning most of a long transcript, for a decode that stutters between
    #    the same word and a little noise rather than repeating cleanly.
    top = max(words.count(w) for w in set(words))
    return len(words) >= 8 and top / len(words) >= 0.6


def is_junk_transcript(t: str, expecting_answer: bool = False) -> bool:
    """True for Whisper's typical silence hallucinations / too-short clips.

    `expecting_answer` — THE AGENT HAS JUST ASKED A QUESTION AND IS WAITING.

    The three-word floor is right for unprompted audio: a caller who has said nothing
    produces "You." or "Thanks for watching.", and forwarding that poisons the transcript.
    It is exactly wrong for an ANSWER. The agent asks "how many people are injured?", the
    caller says "two", Whisper transcribes it perfectly as "2" — and a one-word transcript
    was discarded as a hallucination before the planner ever saw it. The agent then said
    "Sorry, I could not make that out" to a correct answer and asked again.

    That is the same fault as `question_planner._known_victims` requiring a noun, one layer
    earlier and worse: there the answer was rejected, here it never arrived. Fixing only
    the planner fixed only TYPED answers, and the whole point of this console is that
    people SPEAK. Measured on a live voice call, not imagined.

    So when an answer is expected, brevity stops being evidence of junk — but nothing else
    does. The known hallucination phrases and the repetition-loop test still apply, because
    "Thank you." is a hallucination whether or not a question was asked, and a collapsed
    decode is never an answer.
    """
    s = t.strip().lower().strip(".!?, ")
    words = re.findall(r"\S+", s)
    if not words:
        return True
    if s in _JUNK_TRANSCRIPTS or _is_repetition_loop(words):
        return True
    if expecting_answer:
        return False
    return len(words) < 3
