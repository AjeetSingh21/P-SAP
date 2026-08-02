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
"""
from __future__ import annotations

import io
import os
import re
import threading
import wave

import numpy as np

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
_DECODE = dict(
    beam_size=int(os.environ.get("PSAP_ASR_BEAM", "1")),
    temperature=[0.0, 0.2],
    vad_filter=True,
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
            # faster-whisper streams segments instead of returning one dict
            segments, _info = model.transcribe(source, language=language, **_DECODE)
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
    """Transcribe a WAV recorded by st.audio_input or posted by the console."""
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


_JUNK_TRANSCRIPTS = {"you", "thank you", "thanks", "thanks for watching", "bye",
                     "the", "uh", "um", ".", "so"}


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


def is_junk_transcript(t: str) -> bool:
    """True for Whisper's typical silence hallucinations / too-short clips."""
    s = t.strip().lower().strip(".!?, ")
    words = re.findall(r"\S+", s)
    return len(words) < 3 or s in _JUNK_TRANSCRIPTS or _is_repetition_loop(words)
