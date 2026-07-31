"""
PSAP Call Agent — single-page guided demo.
==========================================

One clean top-to-bottom flow:

    1. Configure the pipeline (ASR + LLM + TTS) and run a sample 112/911 call
       through the *real* Call Agent backend (simulated or real-LLM mode).
    2. See the conversation and the structured incident the agent extracted.
    3. See the recommended dispatch (units to send).
    4. See which ambulance actually goes, from which base, and whether the whole
       30-minute chain closes — decided by the coverage optimizer, not the LLM.
       The operator then accepts or overrules the agent; an override must carry a
       reason, and that (state, agent, human, reason) row is the training signal.
    5. Send the receiving hospital a pre-arrival summary, so the bay is ready
       before the ambulance lands. Every time in it is computed, never generated.
    +  Optionally expand the full 80-combination evaluation study.

The agent is recommendation-only — nothing here dispatches a real vehicle. That is
Stage 1 (partial automation, human-in-the-loop) by design.

The backends in ../call_agent_system and ../../resource-allocation are imported/called
unchanged — this file only orchestrates and presents them.
"""

from __future__ import annotations

import html
import json
import os
import random
import re
import sys
import time
from pathlib import Path

import pandas as pd
import altair as alt
import streamlit as st

# --------------------------------------------------------------------------
# Paths + backend import (backends are left completely unmodified)
# --------------------------------------------------------------------------
APP_DIR = Path(__file__).resolve().parent
REPO_ROOT = APP_DIR.parent
BACKEND_DIR = REPO_ROOT / "call_agent_system"
RESULTS_DIR = BACKEND_DIR / "results"
DEMO_DATASET = APP_DIR / "demo_dataset.json"

sys.path.insert(0, str(BACKEND_DIR))
sys.path.insert(0, str(APP_DIR))   # so allocator_client / local_allocator import
                                   # regardless of how the app is launched

from call_agent.config import (  # noqa: E402
    PipelineConfig, ASR_PROFILES, LLM_PROFILES, TTS_PROFILES,
    REQUIRED_FIELDS, CRITICAL_FIELDS,
)
from call_agent.pipeline import CallAgent          # noqa: E402
from call_agent.llm import get_llm                 # noqa: E402
from call_agent.llm.gemini import GeminiFlashLLM   # noqa: E402
from call_agent.extractor import InformationExtractor  # noqa: E402
from data.dataset import load_dataset              # noqa: E402
from evaluation.metrics import score_call          # noqa: E402

# Frontend-side connectors for the MTP-1 Resource Allocator (both leave the
# backend untouched): `alloc` calls the Gemini FastAPI service over HTTP;
# `local` loads the fine-tuned Gemma model (base + LoRA adapter) in-process.
import allocator_client as alloc  # noqa: E402
import local_allocator as local   # noqa: E402
import fleet_dispatcher as fleet  # noqa: E402
import override_log               # noqa: E402
import prearrival                 # noqa: E402
import baseline                   # noqa: E402
import sarvam_llm                 # noqa: E402
import dispatch_policy            # noqa: E402
import extract_v2                 # noqa: E402
import question_planner           # noqa: E402
import handoff                    # noqa: E402

# --------------------------------------------------------------------------
# Display labels
# --------------------------------------------------------------------------
ASR_LABELS = {"deepgram_nova2": "Deepgram Nova-2", "whisper_large": "Whisper large-v3",
              "whisper_base": "Whisper base", "google_asr": "Google ASR"}
# NOTE ON `gemma3_7b`: the backend's identifier says 7B, but the model actually served
# is Gemma-3 **1B** (999.89M params, Q4_K_M) — Gemma 3 has no 7B variant at all, and the
# Ollama tag `gemma3:7b` is a local alias — for the 1B weights on Mac, the 4B on Windows.
# The identifier is a legacy key we cannot change without editing the backend, and the size
# is not knowable from a constant, so the label below stays size-free. `local_model_label()`
# asks Ollama what is actually loaded and that is what the live banner shows.
LLM_LABELS = {"gpt4o": "GPT-4o", "gemini_flash_2_5": "Gemini Flash 2.5",
              "gemma3_7b": "Gemma 3 (local)", "llama2_7b": "Llama 2 (7B)",
              "mistral_7b": "Mistral (7B)"}
TTS_LABELS = {"deepgram_aura": "Deepgram Aura", "google_tts": "Google TTS",
              "gtts": "gTTS", "pyttsx3": "pyttsx3"}

FIELD_ICONS = {"type": "🚨", "severity": "📊", "location": "📍", "services": "🚑",
               "victims": "🧑", "hazards": "⚠️", "emotion": "😟"}

# (import_module, env_key, how-to hint) for each LLM in real mode
REAL_INFO = {
    "gpt4o": ("openai", "OPENAI_API_KEY", "`pip install openai` and set OPENAI_API_KEY"),
    "gemini_flash_2_5": ("google.generativeai", "GEMINI_API_KEY",
                         "`pip install google-generativeai` and set GEMINI_API_KEY"),
    "gemma3_7b": (None, None, "needs a local Ollama server (`ollama run gemma3:7b`)"),
    "llama2_7b": (None, None, "needs a local Ollama server (`ollama run llama2:7b`)"),
    "mistral_7b": (None, None, "needs a local Ollama server (`ollama run mistral:7b`)"),
}
PCR_HELP = "PCR = Police Control Room van (police response unit)."

# --------------------------------------------------------------------------
# Page config + light styling
# --------------------------------------------------------------------------
st.set_page_config(page_title="PSAP Call Agent", page_icon="🚨",
                   layout="wide", initial_sidebar_state="collapsed")

st.markdown("""
<style>
.block-container {padding-top: 2rem; padding-bottom: 3rem; max-width: 1080px;}
.hero {background: linear-gradient(100deg,#1c7ed6 0%,#1864ab 100%);
       color:#fff; padding:1.4rem 1.7rem; border-radius:16px; margin-bottom:1rem;
       box-shadow:0 6px 22px rgba(24,100,171,.28);}
.hero h1 {color:#fff; margin:0; font-size:1.7rem; letter-spacing:.2px;}
.hero p {margin:.4rem 0 0; opacity:.94; font-size:.95rem; line-height:1.5; max-width:74ch;}
.step {display:inline-block; background:#e7f5ff; color:#1864ab; border:1px solid #a5d8ff;
       padding:5px 11px; border-radius:999px; font-weight:600; font-size:.82rem;
       white-space:nowrap; margin:2px 0;}
.arrow {color:#adb5bd; font-weight:700; margin:0 5px;}
.sec {font-size:1.15rem; font-weight:700; color:#1864ab; margin:.4rem 0 .2rem;}
.field-row {display:flex; align-items:center; justify-content:space-between;
            padding:9px 13px; border-radius:10px; margin-bottom:7px;
            background:#f8f9fa; color:#212529; border:1px solid #eceef1;}
.field-row b {color:#212529;}
.field-ok {border-left:4px solid #2f9e44;}
.field-bad {border-left:4px solid #e03131; background:#fff5f5;}
.fv {font-weight:600; color:#212529;}
.gt {color:#e03131; font-size:.82rem;}
.summary-box {background:#fff4e6; border:1px solid #ffd8a8; border-radius:12px;
              padding:14px 16px; font-size:1.02rem; color:#5f3d00; line-height:1.5;}
[data-testid="stMetricValue"] {font-size:1.5rem;}
</style>
""", unsafe_allow_html=True)


# --------------------------------------------------------------------------
# Environment / API keys (for real mode)
# --------------------------------------------------------------------------
def load_env_keys():
    """Load keys from repo .env (local) and st.secrets (deployed)."""
    envf = REPO_ROOT / ".env"
    if envf.exists():
        for line in envf.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k, v = k.strip(), v.strip().strip('"').strip("'")
            if k and k not in os.environ:
                os.environ[k] = v
    try:
        for k, v in st.secrets.items():
            if isinstance(v, str) and k not in os.environ:
                os.environ[k] = v
    except Exception:
        pass


load_env_keys()


def real_llm_status(llm: str):
    """Return (ready: bool, message: str) for running this LLM in real mode."""
    mod, key, hint = REAL_INFO[llm]
    if mod is not None:
        try:
            __import__(mod)
        except ImportError:
            return False, f"Package missing — {hint}."
        if key and not os.environ.get(key):
            return False, f"API key missing — {hint}."
        return True, "Ready."
    return True, hint


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def field_accuracy(extracted) -> float:
    return sum(extracted.values()) / len(extracted)


def fmt_val(v) -> str:
    if isinstance(v, list):
        return ", ".join(str(x) for x in v) if v else "—"
    if v in (None, ""):
        return "—"
    return str(v)


def _as_int(v) -> int:
    try:
        return max(0, int(float(v)))
    except (TypeError, ValueError):
        return 0


# --- Incident-type enforcement (models occasionally return out-of-vocab types) -
_VALID_TYPES = ("accident", "crime", "fire", "medical")
_TYPE_KEYWORDS = {
    "fire": ("fire", "smoke", "gas", "burn", "blaze", "explos", "flame"),
    "accident": ("accident", "crash", "collision", "vehicle", "car ", "truck", "bike", "hit"),
    "medical": ("medical", "heart", "breath", "injur", "bleed", "unconscious",
                "sick", "stroke", "pregn", "overdose"),
    "crime": ("crime", "break", "robber", "theft", "weapon", "gun", "knife",
              "assault", "attack", "steal", "shoot", "stab"),
}


def normalize_type(t, hazards=(), transcript: str = "") -> str:
    """Clamp the incident type to one of the 4 operational categories."""
    t = str(t or "").strip().lower()
    if t in _VALID_TYPES:
        return t
    hay = " ".join([t, " ".join(map(str, hazards or [])), (transcript or "").lower()])
    for canon, kws in _TYPE_KEYWORDS.items():
        if any(k in hay for k in kws):
            return canon
    return "accident"      # safe default


_JUNK_TRANSCRIPTS = {"you", "thank you", "thanks", "thanks for watching", "bye",
                     "the", "uh", "um", ".", "so"}


def is_junk_transcript(t: str) -> bool:
    """True for Whisper's typical silence hallucinations / too-short clips."""
    s = t.strip().lower().strip(".!?, ")
    return len(s.split()) < 3 or s in _JUNK_TRANSCRIPTS


# Rule-based dispatch derived from the incident the Call Agent already extracted.
# Deterministic, instant, needs no API/model/server — so the demo always completes.
def rule_based_dispatch(extracted: dict) -> dict:
    services = extracted.get("services") or []
    if isinstance(services, str):
        services = [services]
    services = [str(s).lower() for s in services]
    itype = str(extracted.get("type", "")).lower()
    sev = str(extracted.get("severity", "")).lower()
    hazards = [str(h).lower() for h in (extracted.get("hazards") or [])]
    high = sev in ("high", "critical")
    try:
        victims = int(re.sub(r"[^0-9]", "", str(extracted.get("victims", "")) or "0") or 0)
    except ValueError:
        victims = 0

    # HOW MANY vehicles. WHETHER to send one is decided here (from the extracted
    # services and hazards); how many to send is never invented here.
    #
    # The count used to be `min(max(1, victims), 4)` — one ambulance per casualty. That
    # is wrong: an ambulance carries more than one patient, so scaling linearly with the
    # headcount over-dispatches every multi-casualty incident and would strip a district
    # of vehicles for a single bus crash. No control room works that way, and the real
    # log proves it: across 77,342 Delhi incidents, 85% got exactly ONE vehicle and the
    # largest response ever mounted was 7.
    #
    # So the number is read out of the data (`training-kit/learn_dispatch_policy.py`)
    # rather than guessed. `jan2019` is a POLICE MPV log, so it teaches PCR counts and
    # is silent on ambulances — `dispatch_policy` enforces that split, and the ambulance
    # count stays on a conservative sublinear fallback until a real ambulance log exists.
    # The LLM still never picks any of these numbers; a deterministic table does.
    units = dispatch_policy.units_for(itype, sev, victims)

    # The gate and the count answer different questions, and must not contradict each
    # other. The table is keyed on incident TYPE, so it returns 0 fire engines for an
    # `accident` — but a crash with a fuel leak still needs one, and the hazard gate below
    # is what knows that. Whenever a gate says "send this service", the count floors at 1:
    # a gated-on service dispatching zero vehicles is the one outcome that must be
    # impossible here.
    def n(field: str, send: bool) -> int:
        return max(1, int(units[field])) if send else 0

    # AN AMBULANCE GOES WHERE SOMEONE IS HURT — not where someone merely had something happen
    # to them. The gate used to be `victims > 0`, and `victims` counts the people the incident
    # HAPPENED TO, not the people who are injured. Every crime call has a victim — the person
    # whose phone was snatched, the family who feel unsafe — so an ambulance rolled to every
    # burglary and every threatening neighbour. That was 7 of the 10 service errors on the live
    # 30-call run, and no control room works that way.
    #
    # `injured` is what the CALLER reported (extract_v2._injured): asked whether anyone is hurt,
    # the caller on a crash says "yes, someone is hurt" and the caller on a break-in says "yes, I
    # think so". The stabbing victim still gets an ambulance, because the caller says so — which
    # is the whole point, and why this is not simply `itype != "crime"`.
    #
    # It deliberately does NOT key off severity. Severity on this benchmark partly re-encodes the
    # caller's COMPOSURE, so gating an ambulance on it would decide whether to send one from how
    # panicked the caller sounded. That is the one rule this system must never have.
    #
    # ABSENT IS NOT FALSE, AND CONFLATING THEM WITHHELD THE AMBULANCE.
    # `injured` is set ONLY by extract_v2.post_process. Several live paths never go through it:
    # the "Simulated" run mode (run_call re-extracts only when real_llm=True), the PSAP_EXTRACTOR=v1
    # arm, an LLM reply that fails to parse, and e2e_live's isolated arm, which dispatches straight
    # from the ground-truth dict. All of them hand this function an incident with NO `injured` key —
    # and `dict.get` returns None, which is falsy, so the gate silently collapsed to
    # "ambulance in services or medical". A stabbing with two casualties came back
    # ambulance=0, pcr=1: police, and NO AMBULANCE, to two bleeding people. Deleting the old
    # `victims > 0` net without giving those producers an `injured` key is what did it.
    #
    # So: TRUST the signal when it exists, and FALL BACK when it does not. A missing field means
    # "this extractor cannot tell me", not "nobody is hurt" — and the safe answer to "I don't know
    # whether anyone is hurt" is the one that sends the ambulance.
    injured = extracted.get("injured")
    hurt = (victims > 0) if injured is None else bool(injured)
    ambulance = n("ambulance", "ambulance" in services or itype == "medical" or hurt)
    # Police (PCR) — crimes and anything the extractor flagged for police.
    pcr = n("pcr", "police" in services or itype == "crime")
    # Fire engine — genuine fire/gas/explosion incidents, and any FUEL LEAK. A crash with
    # petrol pouring out of the tank gets an engine on standby in any real control room:
    # the hazard is ignition, and it is cheaper to stand one down than to summon it late.
    # (Not every crash — `traffic` alone must never call an engine.)
    fire_triggers = ("fire", "gas", "smoke", "explos", "burn", "fuel", "petrol", "diesel")
    fire = n("fire_engine", itype == "fire"
             or any(any(k in h for k in fire_triggers) for h in hazards))
    return {"ambulance": ambulance, "pcr": pcr, "fire_engine": fire,
            "_why": units["why"], "_learned_fields": units["learned_fields"]}


# --- Live Gemini (real API) — used for the "working live" demo ----------------
def gemini_live_available() -> bool:
    """True if the google-generativeai package + a GEMINI_API_KEY are present."""
    try:
        import google.generativeai  # noqa: F401
    except ImportError:
        return False
    return bool(os.environ.get("GEMINI_API_KEY"))


# Ollama-served local LLMs (no API key, no quota) — the project's local path.
OLLAMA_TAGS = {"gemma3_7b": "gemma3:7b", "llama2_7b": "llama2:7b",
               "mistral_7b": "mistral:7b"}


def ollama_model_available(tag: str = "gemma3:7b") -> bool:
    """True if the local Ollama server has the given model pulled."""
    try:
        import urllib.request
        with urllib.request.urlopen("http://localhost:11434/api/tags", timeout=1.5) as r:
            names = {m.get("name") for m in json.load(r).get("models", [])}
        return tag in names
    except Exception:
        return False


def _ollama_param_size(tag: str) -> str:
    """Parameter count Ollama reports for a tag, tidied: '999.89M' -> '1B', '4.3B' -> '4B'.

    Empty string when the server is down or the tag is absent — callers fall back to a
    size-free label rather than guessing.
    """
    try:
        import urllib.request
        with urllib.request.urlopen("http://localhost:11434/api/tags", timeout=1.5) as r:
            models = json.load(r).get("models", [])
    except Exception:
        return ""
    raw = next((( m.get("details") or {}).get("parameter_size", "")
                for m in models if m.get("name") == tag), "")
    try:
        num, unit = float(raw[:-1]), raw[-1].upper()
    except (ValueError, IndexError):
        return raw
    billions = num / 1000 if unit == "M" else num
    return f"{billions:.0f}B" if billions >= 0.5 else raw


def local_model_label(llm_key: str = "gemma3_7b") -> str:
    """Name the project's local model from what Ollama actually holds, not from a constant.

    ``gemma3:7b`` is a legacy tag the backend asks for; everywhere it is an alias — the
    Windows bootstrap points it at the 4B weights, the Mac instructions at the 1B. A
    hardcoded size is therefore wrong on one platform or the other, so the size is read
    back. Other models keep their static label; only this one is aliased.
    """
    if llm_key != "gemma3_7b":
        return LLM_LABELS.get(llm_key, llm_key)
    size = _ollama_param_size(OLLAMA_TAGS["gemma3_7b"])
    return f"Gemma 3 {size} (local)" if size else "Gemma 3 (local)"


def gemini_live_dispatch(transcript: str) -> dict:
    """Real, live Gemini call → {location, incident_type, ambulance, pcr, fire_engine}.
    Mirrors the Agent_allocator.PY prompt, called directly (no separate server)."""
    import google.generativeai as genai
    genai.configure(api_key=os.environ.get("GEMINI_API_KEY"))
    model = genai.GenerativeModel("gemini-2.5-flash")
    prompt = (
        "You MUST reply with ONLY JSON. No explanation. No extra text.\n"
        'JSON FORMAT:\n{"location":"","incident_type":"",'
        '"ambulance":0,"pcr":0,"fire_engine":0}\n\n'
        f'Now extract details from this conversation:\n"""{transcript}"""')
    resp = model.generate_content(
        prompt, generation_config={"temperature": 0.0,
                                   "response_mime_type": "application/json"})
    return json.loads(resp.text)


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


def whisper_status():
    """(usable_backend_or_None, {backend_name: why_it_failed})."""
    problems = {}
    for name in _ASR_BACKENDS:
        ok, why = _probe_asr_backend(name)
        if ok:
            return name, problems
        problems[name] = why
    return None, problems


def whisper_available() -> bool:
    return whisper_status()[0] is not None


@st.cache_resource(show_spinner=False)
def get_whisper_model():
    # SAY WHAT IS WRONG AND HOW TO FIX IT. Whisper lives in the project venv and not in a
    # system Python, so running this with the wrong interpreter raised a bare ModuleNotFoundError
    # five frames deep inside Streamlit's cache internals — a stack trace that names
    # `cache_utils.py` and never once mentions the venv. Anyone cloning this repo and running
    # `python pipeline_test.py` hit that wall with no idea what to do about it.
    backend, problems = whisper_status()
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
    if backend == "openai-whisper":
        import whisper
        # fp32 fallback: `small` needs ~1 GB here, so drop to `base` rather than
        # exhaust a 7.4 GB machine. Quality suffers; running at all matters more.
        return backend, whisper.load_model("base")
    from faster_whisper import WhisperModel
    # int8 on CPU: no GPU on the demo machines, and quantisation costs little on
    # 112-call audio while roughly halving what `small` would otherwise need.
    return backend, WhisperModel("small", device="cpu", compute_type="int8")


def _wav_to_16k_mono(wav_bytes: bytes):
    """Decode a WAV (from st.audio_input) to a 16 kHz mono float32 array —
    directly, so Whisper needs no ffmpeg."""
    import io
    import wave
    import numpy as np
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


def transcribe_audio(wav_bytes: bytes, language: str | None = "hi") -> str:
    """Transcribe a WAV recorded by st.audio_input."""
    backend, model = get_whisper_model()
    audio = _wav_to_16k_mono(wav_bytes)
    if backend == "openai-whisper":
        return model.transcribe(audio, fp16=False, language=language)["text"].strip()
    # faster-whisper streams segments instead of returning one dict
    segments, _info = model.transcribe(audio, language=language)
    return "".join(seg.text for seg in segments).strip()


# Uploading a file is the portable path. st.audio_input needs getUserMedia, which
# the browser can refuse for reasons the app cannot see or fix — a denied
# permission, a locked-down profile, no input device — and all the user gets is
# the widget's own "An error has occurred, please try again." A file upload needs
# no permission and no microphone, so the live-voice demo still works anywhere.
AUDIO_UPLOAD_TYPES = ["wav", "mp3", "m4a", "ogg", "flac", "webm", "mp4"]


def transcribe_any(file_bytes: bytes, filename: str = "recording.wav",
                   language: str | None = "hi") -> str:
    """Transcribe recorded OR uploaded audio, in whatever format it arrived."""
    import io
    backend, model = get_whisper_model()
    if backend == "faster-whisper":
        # PyAV ships with faster-whisper and decodes every format above
        # in-process, so no ffmpeg has to be on PATH.
        segments, _info = model.transcribe(io.BytesIO(file_bytes), language=language)
        return "".join(seg.text for seg in segments).strip()
    # openai-whisper shells out to ffmpeg for anything it has not already been
    # handed as an array, so here only WAV (which we decode ourselves) is safe.
    if filename.lower().endswith(".wav"):
        return transcribe_audio(file_bytes, language=language)
    raise RuntimeError(
        f"The active backend (openai-whisper) needs ffmpeg to read {filename!r}. "
        "Upload a .wav instead, or install the other backend:\n"
        "  .venv\\Scripts\\python.exe -m pip install faster-whisper")


def extract_from_text(transcript: str, llm_key: str) -> dict:
    """Run the real LLM extractor on an arbitrary transcript (a recorded call).

    `sarvam` routes to Sarvam AI, which is built for Hinglish and code-switched Indian
    speech — the way 112 calls are actually made. Every model here gets the SAME prompt
    (`EXTRACTION_PROMPT_V2`) and the SAME deterministic post-processing, so choosing
    between them is a comparison of models, not of scaffolding.

    That parity is the whole point, and it is worth stating why. The v2 prompt gives the
    model a decision rule for `type` and a rubric for `severity` instead of four bare
    adjectives; measured head-to-head on 30 held-out calls it lifts task success from
    0.27 to 0.63 (`mtp2_eval/ab_extract_results.json`). Routing Sarvam through v2 while
    leaving the local model on the old prompt would have handed Sarvam that +0.37 for
    free and called it a model difference.
    """
    if llm_key == "sarvam":
        return sarvam_llm.extract(transcript)

    llm = make_real_llm(llm_key, 42)
    prompt = extract_v2.EXTRACTION_PROMPT_V2.format(conversation=transcript)
    reply = (llm._request(prompt, "") if hasattr(llm, "_request")
             else llm.chat("", [], prompt).text)

    raw = extract_v2.parse_json(reply)
    if not raw:
        # Fail loudly. post_process() fills unknown fields with defaults, so an
        # unparseable reply would otherwise sail through as a confident, plausible,
        # entirely invented incident — the worst failure mode a dispatch system has.
        raise RuntimeError(
            f"{llm_key} returned no usable JSON. Extraction cannot proceed on a reply "
            f"the system could not read: {reply[:200]!r}"
        )
    out = extract_v2.post_process(raw, transcript)
    # Keep the model's own answer. It is what lets a clarifying answer be folded in by
    # re-deriving locally instead of paying for another model round-trip — see `_commit`.
    out["_raw"] = raw
    return out


@st.cache_data(show_spinner=False)
def get_calls():
    return load_dataset(path=str(DEMO_DATASET))


@st.cache_data(show_spinner=False)
def get_results():
    df = pd.read_csv(RESULTS_DIR / "combo_results.csv")
    df["combo"] = (df["asr"].map(ASR_LABELS) + " + " + df["llm"].map(LLM_LABELS)
                   + " + " + df["tts"].map(TTS_LABELS))
    return df


class _GeminiFixed(GeminiFlashLLM):
    """Gemini's chat API needs role 'model', not 'assistant'. Backend untouched."""
    def _chat_real(self, system, history, user):
        fixed = [{"role": "model" if m["role"] == "assistant" else m["role"],
                  "content": m["content"]} for m in history]
        return super()._chat_real(system, fixed, user)


def _ollama_request_json(self, prompt: str, system: str = "") -> str:
    """Drop-in for the backend's Ollama call that constrains the reply to valid
    JSON. Small local models (e.g. Gemma 3 1B) otherwise emit unquoted enum
    values and ``` code fences, which the backend's strict json.loads parser
    rejects — leaving every field null. Ollama's `format: "json"` forces
    syntactically valid JSON via constrained decoding. Backend left untouched."""
    import urllib.request
    payload = json.dumps({
        "model": self._model, "prompt": prompt, "system": system,
        "options": {"temperature": self.temperature},
        "format": "json", "stream": False,
        # KEEP THE MODEL RESIDENT BETWEEN CALLS. Ollama evicts an idle model after five
        # minutes by default, and the next call then pays a full reload: measured at 7 s
        # for the 1B and 16-31 s for the 4B on an 8 GB machine. That reload is what makes
        # the 4B look ten times slower than it is — generation itself is 14 s vs 7 s.
        # An operator pausing between calls must not be charged a cold start, so the
        # lifetime is set per-request rather than via OLLAMA_KEEP_ALIVE: an env var only
        # helps on a machine somebody remembered to configure, and this has to be right
        # on the mentor's laptop too.
        "keep_alive": "30m",
    }).encode()

    # 30 SECONDS WAS TOO TIGHT AND IT KILLED A CLEAN RUN AT CALL 22 OF 30. Constrained
    # JSON decoding on a CPU-only 1B model is occasionally slow — a long transcript, a
    # cold cache, another process breathing — and a single slow call raised TimeoutError,
    # which propagated straight out of extraction. In the app that is a crash mid-call.
    #
    # An emergency system must not fall over because a model took 35 seconds. Retry once,
    # then fail with something the operator can act on rather than a bare socket error.
    last: Exception | None = None
    for attempt in (1, 2):
        try:
            req = urllib.request.Request(f"{self._host}/api/generate", data=payload,
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=120) as resp:
                return json.loads(resp.read().decode()).get("response", "")
        except (TimeoutError, OSError) as exc:      # socket timeouts, refused, reset
            last = exc
    raise RuntimeError(
        f"The local model did not answer after two attempts ({last}). Is Ollama running? "
        f"Try: ollama run {self._model}"
    ) from last


def _ollama_request_chat(self, prompt: str, system: str = "") -> str:
    """Drop-in for the backend's Ollama call for CONVERSATION, not extraction.

    `format:"json"` is right for extraction and catastrophic for dialogue: asked to
    speak a sentence under constrained JSON decoding, a 1B Gemma emits an open brace and
    then grinds until the socket times out. Extraction and conversation are different
    decoding problems and need different clients.

    `num_predict` caps the reply — an operator turn is one short question, and without a
    cap a small model will monologue until it hits the timeout anyway.
    """
    import urllib.request
    payload = json.dumps({
        "model": self._model, "prompt": prompt, "system": system,
        "options": {"temperature": self.temperature, "num_predict": 80},
        "stream": False,
        "keep_alive": "30m",            # see `_ollama_request_json` — same reason
    }).encode()
    last: Exception | None = None
    for attempt in (1, 2):                          # same retry as the JSON client
        try:
            req = urllib.request.Request(f"{self._host}/api/generate", data=payload,
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=120) as resp:
                return json.loads(resp.read().decode()).get("response", "")
        except (TimeoutError, OSError) as exc:
            last = exc
    raise RuntimeError(
        f"The local model did not answer after two attempts ({last}). Is Ollama running?"
    ) from last


def make_real_llm(llm: str, seed: int, *, chat: bool = False):
    """`chat=True` for talking, default for extracting. See `_ollama_request_chat`."""
    if llm == "gemini_flash_2_5":
        return _GeminiFixed(mode="real", seed=seed)
    inst = get_llm(llm, mode="real", seed=seed)
    if llm in OLLAMA_TAGS:            # local Ollama models
        import types
        fn = _ollama_request_chat if chat else _ollama_request_json
        inst._request = types.MethodType(fn, inst)
    return inst


def build_agent(asr, llm, tts, seed, real_llm=False):
    cfg = PipelineConfig(asr=asr, llm=llm, tts=tts, mode="simulated", seed=seed)
    agent = CallAgent(cfg)
    if real_llm:
        agent.extractor = InformationExtractor(make_real_llm(llm, seed))
    return agent


def run_call(asr, llm, tts, call, noisy, seed=42, real_llm=False):
    """Drive the backend pipeline, then re-extract with v2. Backend untouched.

    The backend's own extractor runs the OLD prompt, and it is handed `ground_truth=` —
    so on a real model it is the weaker extractor, and on a simulated one it is scoring
    itself against the answer key. Either way this app should not report its output.
    v2 re-reads `trace.transcript`, which is the ASR'd text the backend actually produced:
    the ASR degradation is preserved, the extraction LLM is swapped, and ground truth is
    never in scope. That keeps the measured effect of noisy audio real while removing the
    two things that made the extraction number untrustworthy.

    Only for `real_llm` — with a simulated LLM there is no live model to re-extract with.
    """
    agent = build_agent(asr, llm, tts, seed, real_llm=real_llm)
    trace = agent.handle_call(clean_conversation=call.clean_conversation,
                              ground_truth=call.extracted_info,
                              call_id=call.call_id, noisy=noisy)
    # PSAP_EXTRACTOR=v1 leaves the backend's original extraction in place. This exists so
    # v1 and v2 can be compared through the SAME harness on the SAME transcripts — the
    # only way to attribute an end-to-end change to the prompt rather than to whatever
    # else moved. Default is v2.
    if os.environ.get("PSAP_EXTRACTOR", "v2").lower() == "v1":
        return trace
    if real_llm and getattr(trace, "transcript", ""):
        t0 = time.perf_counter()
        instance = make_real_llm(llm, seed)
        prompt = extract_v2.EXTRACTION_PROMPT_V2.format(conversation=trace.transcript)
        reply = (instance._request(prompt, "") if hasattr(instance, "_request")
                 else instance.chat("", [], prompt).text)
        raw = extract_v2.parse_json(reply)
        if raw:
            trace.extracted = extract_v2.post_process(raw, trace.transcript)
            # The extra call is real time the operator would wait for. Count it, so the
            # latency we report is the latency this pipeline actually costs.
            trace.total_latency = getattr(trace, "total_latency", 0.0) + (
                time.perf_counter() - t0)
    return trace


@st.cache_resource(show_spinner=False)
def get_finetuned_allocator():
    return local.FineTunedAllocator()


# --------------------------------------------------------------------------
# UI sections
# --------------------------------------------------------------------------
def header():
    st.markdown("""
    <div class="hero">
      <h1>🚨 PSAP Call Agent</h1>
      <p>An AI emergency call-taker: it listens to a 112/911 call, talks back, turns
      it into a structured incident, and recommends what to dispatch — end to end.</p>
    </div>
    """, unsafe_allow_html=True)
    st.markdown(
        '<div style="margin:.1rem 0 1rem;">'
        '<span class="step">🎙️ Caller</span><span class="arrow">→</span>'
        '<span class="step">📝 ASR</span><span class="arrow">→</span>'
        '<span class="step">🧠 LLM</span><span class="arrow">→</span>'
        '<span class="step">🔊 TTS</span><span class="arrow">→</span>'
        '<span class="step">📋 Incident</span><span class="arrow">→</span>'
        '<span class="step">🚑 Dispatch</span></div>',
        unsafe_allow_html=True)


def call_label(c):
    gt = c.extracted_info
    tag = "🔊 noisy" if c.is_noisy else "✅ clean"
    return f"#{c.call_id} — {gt.get('type')} / {gt.get('emotion')} ({tag})"


def section_configure(calls):
    st.markdown('<div class="sec">1 · Configure &amp; run a call</div>', unsafe_allow_html=True)

    local_ok = ollama_model_available("gemma3:7b")     # project's local model
    c1, c2, c3 = st.columns(3)
    asr = c1.selectbox("🎙️ ASR (speech-to-text)", list(ASR_PROFILES),
                       format_func=lambda k: ASR_LABELS[k])
    pref_llm = "gemma3_7b" if local_ok else "gemini_flash_2_5"
    llm = c2.selectbox("🧠 LLM (dispatcher brain)", list(LLM_PROFILES),
                       index=list(LLM_PROFILES).index(pref_llm),
                       format_func=lambda k: LLM_LABELS[k])
    tts = c3.selectbox("🔊 TTS (text-to-speech)", list(TTS_PROFILES),
                       format_func=lambda k: TTS_LABELS[k])

    if "call_idx" not in st.session_state:
        st.session_state.call_idx = 0
    st.session_state.call_idx = min(st.session_state.call_idx, len(calls) - 1)
    c4, c5 = st.columns([4, 1])
    sel = c4.selectbox("Sample 112/911 call", range(len(calls)),
                       format_func=lambda i: call_label(calls[i]),
                       index=st.session_state.call_idx, key="call_select")
    if c5.button("🎲 Random", width="stretch"):
        st.session_state.call_idx = random.randrange(len(calls))
        st.rerun()
    call = calls[sel]

    # Run mode — Live (real model) is the prominent default. Availability is
    # checked for the *selected* engine (local Ollama / Gemini / OpenAI).
    is_local_llm = llm in OLLAMA_TAGS
    if is_local_llm:
        live_ok = ollama_model_available(OLLAMA_TAGS[llm])
    elif llm == "gemini_flash_2_5":
        live_ok = gemini_live_available()
    else:
        live_ok = real_llm_status(llm)[0]
    mode = st.radio("Run mode",
                    ["🔴 Live — real model", "⚡ Simulated — instant"],
                    index=0 if live_ok else 1, horizontal=True,
                    help="Live: the incident extraction runs on the real selected model "
                         "(local Ollama, Gemini, or OpenAI). Simulated: instant & "
                         "deterministic, no model. In both, ASR & TTS are simulated — "
                         "the sample calls are text, not audio.")
    real_llm = mode.startswith("🔴")
    if real_llm and not live_ok:
        if is_local_llm:
            st.warning(f"⚠️ {LLM_LABELS[llm]} isn't available in Ollama "
                       f"(`ollama pull {OLLAMA_TAGS[llm]}`) — using Simulated.")
        else:
            st.warning(f"⚠️ {LLM_LABELS[llm]}: {real_llm_status(llm)[1]} — using Simulated.")
        real_llm = False
    elif real_llm and is_local_llm:
        st.caption(f"🛰️ **Live (local):** extraction runs on **{local_model_label(llm)} via "
                   "Ollama** — no API key, no quota, nothing leaves this computer. "
                   "(ASR/TTS simulated — calls are text.)")
    elif real_llm:
        eng = "gemini-2.5-flash" if llm == "gemini_flash_2_5" else LLM_LABELS[llm]
        st.caption(f"🛰️ **Live:** the extracted incident is produced by a real "
                   f"**{eng}** call. (ASR/TTS stay simulated — sample calls are text.)")

    seed, noisy = 42, call.is_noisy
    with st.expander("⚙️ Advanced options"):
        seed = int(st.number_input("Seed", 0, 9999, 42, 1))
        noisy = st.toggle("Simulate noisy audio (background noise / panic)",
                          value=call.is_noisy)

    if st.button("🔴 Run call — LIVE" if real_llm else "▶️  Run call",
                 type="primary", width="stretch"):
        try:
            with st.spinner(f"Contacting {LLM_LABELS[llm]} live…" if real_llm
                            else "Running ASR → LLM → TTS …"):
                trace = run_call(asr, llm, tts, call, noisy, seed=seed, real_llm=real_llm)
            st.session_state.trace = trace
            st.session_state.trace_call = call
            st.session_state.trace_real = real_llm
        except Exception as exc:  # real-mode failures land here
            msg = str(exc)
            if "429" in msg or "quota" in msg.lower() or "exhausted" in msg.lower():
                st.warning(f"⏳ {LLM_LABELS[llm]} hit its API rate/quota limit. "
                           "Wait ~30s and retry, or switch to Simulated.")
            else:
                st.error(f"Live mode failed for {LLM_LABELS[llm]}: {exc}\n\n"
                         f"Tip: {REAL_INFO[llm][2]}.")


def section_results():
    trace = st.session_state.trace
    call = st.session_state.trace_call
    sc = score_call(trace.extracted, call.extracted_info)
    acc = field_accuracy(sc["per_field"])

    st.markdown('<div class="sec">2 · What the agent understood</div>', unsafe_allow_html=True)
    if st.session_state.get("trace_real"):
        st.caption("🛰️ Extracted by the **real model API** (live), not the simulator.")

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Task success", "✅ Yes" if sc["critical_ok"] else "❌ No",
              help="All 4 critical fields (type, severity, location, services) correct.")
    m2.metric("Field accuracy", f"{acc:.0%}")
    m3.metric("Call latency", f"{trace.total_latency:.1f}s")
    m4.metric("Turns", trace.turns)

    left, right = st.columns([1.1, 1])
    with left:
        st.markdown("##### 💬 Conversation")
        for line in trace.transcript.split("\n"):
            if line.startswith("Caller:"):
                with st.chat_message("user", avatar="🧑"):
                    st.write(line[len("Caller:"):].strip())
            elif line.startswith("Operator:"):
                with st.chat_message("assistant", avatar="🎧"):
                    st.write(line[len("Operator:"):].strip())
    with right:
        st.markdown("##### 📋 Extracted incident vs. ground truth")
        rows_html = ""
        for f in REQUIRED_FIELDS:
            ok = sc["per_field"][f]
            crit = " · critical" if f in CRITICAL_FIELDS else ""
            cls = "field-ok" if ok else "field-bad"
            mark = "✅" if ok else "❌"
            gt_html = ("" if ok else
                       f'<span class="gt">truth: {fmt_val(call.extracted_info.get(f))}</span>')
            rows_html += (
                f'<div class="field-row {cls}">'
                f'<span>{FIELD_ICONS[f]} <b>{f}</b>'
                f'<span style="color:#868e96;font-size:.75rem;">{crit}</span></span>'
                f'<span style="text-align:right;"><span class="fv">{fmt_val(trace.extracted.get(f))}</span> '
                f'{mark}<br>{gt_html}</span></div>')
        st.markdown(rows_html, unsafe_allow_html=True)


def section_dispatch():
    trace = st.session_state.trace
    call = st.session_state.get("trace_call")
    transcript = trace.transcript
    call_id = getattr(call, "call_id", None)

    st.markdown('<div class="sec">3 · Recommended dispatch</div>', unsafe_allow_html=True)
    method = st.radio(
        "Allocation method", ["⚡ Quick", "🔴 Gemini (live)", "🤖 Fine-tuned Gemma"],
        index=0, horizontal=True,
        help="Quick = instant units from the (live) extracted incident — no API, "
             "no quota. Gemini (live) = a REAL Gemini API call returning unit counts. "
             "Fine-tuned Gemma = the MTP-1 thesis model (local).")

    if method.startswith("🔴"):
        _dispatch_gemini_live(transcript, call_id)
    elif method.startswith("⚡"):
        d = rule_based_dispatch(trace.extracted)
        st.caption("Derived from the extracted incident above — no API or model needed.")
        r1, r2, r3 = st.columns(3)
        r1.metric("🚑 Ambulance", d["ambulance"])
        r2.metric("🚓 PCR", d["pcr"], help=PCR_HELP)
        r3.metric("🚒 Fire engine", d["fire_engine"])
    else:
        _dispatch_finetuned(transcript, call_id)


def _dispatch_finetuned(transcript, call_id):
    ready, msg = local.check_requirements()
    if not ready:
        st.warning("⚠️ " + msg)
        return
    st.caption("Uses the **re-tuned** gemma-2b LoRA (MTP-1 model, retrained properly on "
               "the Delhi dispatch data) — reads the call and predicts the incident nature "
               "+ units. Runs locally, no API.")
    if st.button("🤖 Run re-tuned allocator", type="primary"):
        try:
            with st.spinner("Loading the re-tuned model (first run ~1 min)…"):
                res = get_finetuned_allocator().dispatch(transcript)
            st.session_state.ft_result = res
            st.session_state.ft_for = call_id
        except Exception as exc:  # noqa: BLE001
            st.error(f"Fine-tuned model failed: {exc}")
    res = st.session_state.get("ft_result")
    if isinstance(res, dict):
        if st.session_state.get("ft_for") != call_id:
            st.caption("ℹ️ Recommendation is from a previous call — re-run for this one.")
        # Lead with the model's reliable output (incident nature); the raw
        # call-signs are kept only in the expander (unreliable on free-form calls).
        st.markdown(
            f'<div class="summary-box">🚨 <b>Incident nature:</b> '
            f'{fmt_val(res.get("nature"))}</div>', unsafe_allow_html=True)
        st.metric("🔢 Units to dispatch", _as_int(res.get("vehicle_count")))
        st.caption("🛰️ Produced just now by the local re-tuned gemma-2b LoRA adapter "
                   "(MTP-1 dispatcher). Nature is its reliable output (~0.85 on real "
                   "Delhi narratives).")
        with st.expander("Raw model output"):
            st.code(res.get("raw") or "", language="text")


def _dispatch_gemini_live(transcript, call_id):
    if not gemini_live_available():
        st.warning("⚠️ No GEMINI_API_KEY in .env — use ⚡ Quick instead.")
        return
    if st.button("🔴 Allocate — LIVE Gemini", type="primary"):
        try:
            with st.spinner("Asking Gemini live…"):
                st.session_state.glive = gemini_live_dispatch(transcript)
                st.session_state.glive_for = call_id
        except Exception as exc:  # noqa: BLE001
            m = str(exc)
            if "429" in m or "quota" in m.lower() or "exhausted" in m.lower():
                st.warning("⏳ Gemini hit its rate/quota limit — wait ~30s and retry.")
            else:
                st.error(f"Live dispatch failed: {exc}")
    r = st.session_state.get("glive")
    if r:
        if st.session_state.get("glive_for") != call_id:
            st.caption("ℹ️ Dispatch is from a previous call — re-run for this one.")
        st.markdown(
            f'<div class="summary-box">📍 <b>Location:</b> {fmt_val(r.get("location"))}'
            f' &nbsp;·&nbsp; 🚨 <b>Type:</b> {fmt_val(r.get("incident_type"))}</div>',
            unsafe_allow_html=True)
        r1, r2, r3 = st.columns(3)
        r1.metric("🚑 Ambulance", _as_int(r.get("ambulance")))
        r2.metric("🚓 PCR", _as_int(r.get("pcr")), help=PCR_HELP)
        r3.metric("🚒 Fire engine", _as_int(r.get("fire_engine")))
        st.caption("🛰️ Produced live by `gemini-2.5-flash` just now.")


def _recommended_ambulances(extracted: dict, call_id) -> int:
    """How many ambulances the dispatch step asked for.

    Prefers a live Gemini result if one is on screen for THIS call; otherwise falls
    back to the rule-based count derived from the extracted incident.
    """
    r = st.session_state.get("glive")
    if isinstance(r, dict) and st.session_state.get("glive_for") == call_id:
        return _as_int(r.get("ambulance"))
    return _as_int(rule_based_dispatch(extracted).get("ambulance"))


def section_unit_assignment():
    """Which ambulance goes, from where, and does the 30-minute chain close?

    This is the one decision the language model never makes. The LLM reads the call
    and says an ambulance is needed; the coverage optimizer — which knows where the
    fleet is parked and how long every base takes to reach every zone — says WHICH
    ambulance goes. Splitting it this way is deliberate: an LLM has no basis for
    choosing a vehicle, and a solver has no basis for reading a transcript.
    """
    trace = st.session_state.trace
    call = st.session_state.get("trace_call")
    call_id = getattr(call, "call_id", None)
    extracted = trace.extracted or {}

    st.markdown('<div class="sec">4 · Which ambulance, and from where</div>',
                unsafe_allow_html=True)

    ready, msg = fleet.check_requirements()
    if not ready:
        st.info("🚑 Unit assignment is unavailable — " + msg)
        return None

    fd = fleet.get_dispatcher()
    location = str(extracted.get("location") or "").strip()
    if not location:
        st.warning("⚠️ No location was extracted from the call — a unit cannot be assigned.")
        return None

    # --- resolve the caller's location to one of the 174 demand zones -------
    cands = fd.match_zone(location)
    if not cands:
        st.warning(f"⚠️ Could not match “{location}” to any Delhi zone.")
        return None

    best = cands[0]
    options = fd.zone_options()
    ids = [z for z, _ in options]

    if best.confident:
        st.caption(f"📍 “{location}” → **{best.name}** "
                   f"(match {best.score:.2f}). Override below if that is wrong.")
        default_idx = ids.index(best.zone_id)
    else:
        st.warning(
            f"⚠️ “{location}” does not clearly name a known zone — closest guess is "
            f"**{best.name}** (match {best.score:.2f}). **Confirm the zone before dispatching.**")
        default_idx = ids.index(best.zone_id)

    c1, c2 = st.columns([3, 1])
    zone_id = c1.selectbox(
        "Zone (operator confirms)", ids, index=default_idx,
        format_func=lambda z: dict(options)[z],
        help="The optimizer works on the 174 police-station zones. The LLM's free-text "
             "location is only a hint — the operator confirms it.")
    n_amb = c2.number_input(
        "Ambulances", min_value=0, max_value=8,
        value=_recommended_ambulances(extracted, call_id), step=1,
        help="Taken from the dispatch recommendation above; adjust if needed.")

    if n_amb == 0:
        st.info("The recommendation does not call for an ambulance on this incident.")
        return None

    zone = next((c for c in cands if c.zone_id == zone_id), None)
    d = fd.dispatch(zone_id, int(n_amb), zone=zone,
                    alternatives=[c for c in cands if c.zone_id != zone_id])

    # --- the units ---------------------------------------------------------
    st.markdown("##### 🚑 Units assigned")
    st.dataframe(
        pd.DataFrame([{
            "Unit": a.unit,
            "From base": a.base_name,
            "ETA to scene": f"{a.eta_min:.1f} min",
            "Can still make 30 min": "✅" if a.within_budget else "❌",
        } for a in d.assignments]),
        hide_index=True, width="stretch")

    # --- reconcile NEEDED against REACHABLE ---------------------------------
    # The policy said how many this incident warrants; the optimizer has just said how
    # many can physically get there. Those two answers used to pass each other without
    # meeting: a shortfall surfaced as a red box AFTER the decision, and a unit that
    # arrived too late to close the 30-minute chain was not remarked on at all.
    # `reconcile` is where the two are put together and a human is called if they differ.
    rec = dispatch_policy.reconcile(
        needed=int(n_amb),
        reachable=len(d.assignments),
        within_budget=sum(1 for a in d.assignments if a.within_budget),
        budget_min=d.time_budget_min,
    )
    if rec["escalate"]:
        icon = {"total": "🚨", "partial": "🚨", "late": "⚠️"}.get(rec["severity_of_gap"], "⚠️")
        st.error(f"{icon} **Operator action required**\n\n"
                 + "\n\n".join(f"- {r}" for r in rec["reasons"])
                 + (f"\n\n*Fleet of {fd.fleet_size}; "
                    f"{rec['send']} of {rec['needed']} despatched.*"))
    st.session_state["last_reconcile"] = rec

    # --- the 30-minute chain ----------------------------------------------
    st.markdown("##### ⏱️ The 30-minute chain")
    legs = d.chain()
    m = st.columns(4)
    for col, (label, mins) in zip(m, legs):
        col.metric(label, f"{mins:.1f} min")
    headroom = fleet.TOTAL_BUDGET_MIN - d.total_min
    m[3].metric("Total", f"{d.total_min:.1f} min",
                delta=f"{headroom:+.1f} min vs 30",
                delta_color="normal" if d.meets_standard else "inverse")

    st.caption(f"🏥 Receiving hospital: **{d.hospital_name}** "
               f"({d.hospital_min:.1f} min from the scene) · "
               f"this zone's time budget to *reach* the scene is "
               f"**T_i = {d.time_budget_min:.1f} min**.")

    # NEAREST IS NOT THE SAME AS ABLE TO RECEIVE. The chain above is timed against the
    # nearest hospital, and only 38 of the 990 hospitals in the build are tagged as
    # emergency-capable — so for most zones that green tick is measured against a door
    # the ambulance would be turned away from. Say so before claiming the standard is met.
    if not d.hospital_can_receive and d.ed_name:
        ed_total = d.travel_to_scene + fleet.ON_SCENE_MIN + d.ed_min
        st.warning(
            f"🏥 **{d.hospital_name} is not tagged as able to receive emergencies.**\n\n"
            f"Nearest emergency-capable hospital is **{d.ed_name}**, "
            f"**{d.ed_min:.1f} min** from the scene — a real chain of "
            f"**{ed_total:.1f} min**"
            + (f", which is **{ed_total - 30:.1f} min over** the standard."
               if ed_total > 30 else ", still inside the standard.")
            + "\n\nOnly 38 of 990 hospitals in the build carry an emergency tag. "
              "Confirm the destination with the operator before committing.")

    if d.meets_standard:
        qualifier = "" if d.hospital_can_receive else " — but see the hospital warning above"
        st.success(f"✅ **Chain closes in {d.total_min:.1f} min** — inside the 30-minute "
                   f"standard{qualifier}.")
    else:
        st.error(f"❌ **Chain takes {d.total_min:.1f} min — over the 30-minute standard.** "
                 f"No fleet placement fixes this; the nearest receiving hospital is too far.")

    st.caption("🛰️ Unit and base chosen by the **coverage optimizer** "
               f"(static MEXCLP plan, {fd.fleet_size} ambulances across {fd.bases_used} bases) — "
               "not by the language model. Travel times are calibrated on the 2018 Delhi "
               "dispatch log; the implied speed is a conservative lower bound, so ETAs are "
               "pessimistic rather than optimistic.")

    _operator_decision(extracted, d, int(n_amb), call_id)
    return d


def _operator_decision(extracted: dict, d, n_amb: int, call_id):
    """The agent recommends; the human decides — and a disagreement is captured, not lost.

    This is the Stage-1 → Stage-2 graduation mechanism. The agent is recommendation-only,
    so nothing here dispatches anything; it records whether the operator agreed, and when
    they did not, *why*. Those (state, agent_decision, human_decision, reason) rows are
    the training signal that teaches the agent to reason like the operator.
    """
    st.markdown("##### 🧑‍✈️ Operator decision")
    st.caption("The agent only recommends. You decide — and if you overrule it, the "
               "disagreement becomes a training example.")

    lead = d.lead
    state = {
        "call_id": call_id,
        "extracted": extracted,
        "zone_id": d.zone.zone_id,
        "zone_name": d.zone.name,
        "zone_match_score": d.zone.score,
    }
    agent_decision = {
        "ambulance": n_amb,
        "pcr": _as_int(rule_based_dispatch(extracted).get("pcr")),
        "fire_engine": _as_int(rule_based_dispatch(extracted).get("fire_engine")),
        "unit": lead.unit if lead else None,
        "base": lead.base_name if lead else None,
        "hospital": d.hospital_name,
        "eta_min": round(d.travel_to_scene, 1) if lead else None,
    }

    logged_key = f"decision_{call_id}_{d.zone.zone_id}_{n_amb}"
    if st.session_state.get(logged_key):
        st.success("✅ " + st.session_state[logged_key])
        return

    c1, c2 = st.columns(2)

    if c1.button("✅ Accept recommendation", width="stretch"):
        override_log.record_agreement(state, agent_decision)
        st.session_state[logged_key] = "Recommendation accepted — logged as agreement."
        st.rerun()

    with c2.popover("✏️ Override the agent", width="stretch"):
        st.markdown("**What are you sending instead?**")
        o1, o2, o3 = st.columns(3)
        h_amb = o1.number_input("🚑", 0, 8, n_amb, key="ov_amb")
        h_pcr = o2.number_input("🚓", 0, 8, agent_decision["pcr"], key="ov_pcr")
        h_fire = o3.number_input("🚒", 0, 8, agent_decision["fire_engine"], key="ov_fire")

        reason = st.selectbox("Why is the agent wrong?", override_log.REASONS, key="ov_why",
                              help="This is the label the agent learns from — it is the "
                                   "whole point of the override, so it is required.")
        note = st.text_input("Anything else? (optional)", key="ov_note")

        if st.button("Submit override", type="primary"):
            human_decision = dict(agent_decision,
                                  ambulance=int(h_amb), pcr=int(h_pcr), fire_engine=int(h_fire))
            row = override_log.record(state, agent_decision, human_decision, reason, note)
            msg = {
                "escalated": "Override logged — you sent MORE than the agent "
                             "(the agent under-triaged; this is the safety-critical case).",
                "de-escalated": "Override logged — you sent LESS than the agent "
                                "(the agent over-triaged).",
                "redirected": "Override logged — same units, different choice.",
            }[row["direction"]]
            st.session_state[logged_key] = msg
            st.rerun()

    _agreement_panel()


def _agreement_panel():
    """Is the agent good enough to run unsupervised yet? This is what answers that."""
    s = override_log.agreement_stats()
    if not s["n"]:
        st.caption("📊 No decisions logged yet. Once operators start accepting and "
                   "overriding, the agreement rate appears here — it is the criterion "
                   "for graduating to full automation.")
        return

    with st.expander(f"📊 Agent–operator agreement  ({s['n']} decisions logged)"):
        a, b, c = st.columns(3)
        a.metric("Agreement rate", f"{s['agreement_rate']:.0%}")
        b.metric("Under-triage", f"{s['under_triage_rate']:.0%}",
                 help="Operator sent MORE than the agent. The agent recommended too "
                      "little — the dangerous direction of error.",
                 delta_color="inverse")
        c.metric("Overrides", s["escalated"] + s["de_escalated"] + s["redirected"])
        st.caption(f"↑ escalated {s['escalated']} · ↓ de-escalated {s['de_escalated']} "
                   f"· ↔ redirected {s['redirected']}")
        if s["top_reasons"]:
            st.markdown("**Why operators overrule the agent** — this is the bug list:")
            for why, n in s["top_reasons"]:
                st.markdown(f"- {why} — **{n}**")
        st.caption("Under-triage is weighted far more heavily than over-triage: sending "
                   "too few units can cost a life, sending too many costs money. An agent "
                   "with high agreement whose errors are all under-triage is **not** ready "
                   "for Stage 2.")


def section_prearrival(d):
    """The pre-arrival summary the receiving hospital gets before the ambulance lands."""
    trace = st.session_state.trace
    extracted = trace.extracted or {}

    st.markdown('<div class="sec">5 · Pre-arrival summary to the hospital</div>',
                unsafe_allow_html=True)

    if not d.lead:
        st.info("No unit assigned, so there is nothing to hand over.")
        return

    f = prearrival.facts(extracted, d)
    st.caption(f"Sent ahead to **{f['hospital']}** so the bay is ready before "
               f"{f['unit']} arrives.")

    text = prearrival.template(f)

    engine, label = _live_engine()
    if engine and st.toggle("Let the model phrase it (facts stay fixed)", value=False,
                            help="The model may only rewrite the wording. Every number is "
                                 "injected from the optimizer, so the ETA cannot be "
                                 "hallucinated — it was computed, not generated."):
        try:
            with st.spinner(f"Writing the handover with {label}…"):
                llm = make_real_llm(engine, seed=42)
                prose = llm.respond(prearrival.prompt_for_llm(f), "").strip()
            if prose:
                text = prose + "\n\n" + "-" * 48 + "\n" + text
        except Exception as exc:  # noqa: BLE001
            st.warning(f"Model unavailable ({exc}) — showing the computed summary.")

    st.code(text, language="text")

    if not f["within_30_min_standard"]:
        st.error(f"❌ This patient reaches the hospital at **{f['arrival_at_hospital_min']} min** "
                 f"— outside the 30-minute standard. The hospital should be told to expect "
                 f"a longer pre-hospital interval.")

    st.caption("🔒 Every time and unit above is **computed by the optimizer**, not written "
               "by the language model. The model, when used, only rewrites the prose — so "
               "a hallucinated ETA is structurally impossible.")


def section_baseline():
    """The agent against the human it is replacing — measured, not asserted.

    Every other section shows what the agent DOES. This one shows why it matters: the
    four minutes a human spends turning a phone call into a dispatch. That number was
    unknown to this project until it was measured from 109,945 real Delhi dispatches.
    """
    trace = st.session_state.trace
    real = bool(st.session_state.get("trace_real"))
    h = baseline.human()

    st.markdown('<div class="sec">6 · Against the human baseline</div>',
                unsafe_allow_html=True)

    if not baseline.is_measured():
        st.info("Run `training-kit/calibrate.py` to measure the human baseline from "
                "the dispatch log. Showing the previously measured values.")

    c = baseline.compare(trace.total_latency)

    st.caption(
        f"A human call-taker takes a median **{h['median_min']:.2f} minutes** to turn a "
        f"112 call into a dispatched unit — measured over **{h['n_rows']:,} real Delhi "
        f"dispatches**. That delay is *not* congestion: call volume swings 10.8× across "
        f"the day while the delay stays flat (r = +{h['corr_volume_vs_delay']:.3f}), and "
        f"fleet utilisation is only 11%. Nobody is waiting for a vehicle. **They are "
        f"waiting for a human to finish processing the call.**")

    a, b, d = st.columns(3)
    a.metric("🧑‍✈️ Human call-taker", f"{c['human_seconds']:.0f}s",
             help=f"Median {h['median_min']:.2f} min, mean {h['mean_min']:.2f} min, "
                  f"p90 {h['p90_min']:.2f} min — Delhi Police dispatch log, Jan 2019.")
    b.metric("🤖 This agent", f"{c['agent_seconds']:.1f}s",
             delta=f"−{c['saved_seconds']:.0f}s",
             help="ASR + LLM + TTS + extraction for the call you just ran.")
    d.metric("Speed-up", f"{c['speedup']:.0f}×")

    if not real:
        st.warning("⚠️ This call ran in **simulated** mode, so the agent's latency is a "
                   "calibrated profile, not a real measurement. Switch on real-LLM mode "
                   "for a latency you can quote.")

    st.markdown(
        f'<div class="summary-box">⏱️ At Delhi\'s volume of '
        f'<b>{c["calls_per_month"]:,} calls a month</b>, closing that gap would return '
        f'roughly <b>{c["saved_hours_per_month"]:,.0f} hours</b> of call-handling time — '
        f'every month. For a cardiac arrest, four minutes is the difference between '
        f'recovery and brain death.</div>', unsafe_allow_html=True)

    # The caveat is not a footnote. It is the finding.
    st.error(
        f"**But speed is the easy half, and this agent is not yet good enough to take "
        f"that time.** It scores **{baseline.AGENT_FIELD_ACCURACY:.0%} field accuracy** "
        f"and only **{baseline.AGENT_E2E_TASK_SUCCESS:.1%} end-to-end task success** — "
        f"error compounds across the extraction → dispatch handoff. A wrong dispatch "
        f"delivered in two seconds is worse than a correct one in four minutes.\n\n"
        f"So the {c['saved_hours_per_month']:,.0f} hours above are an **opportunity, "
        f"measured — not an achievement, claimed.** The remaining work is accuracy, "
        f"not latency.")


def _live_engine(allow_cloud: bool = False):
    """Pick a live extraction engine — the local model first.

    The local model needs no key, no quota and no network, and the caller's words never
    leave the machine. For emergency calls that is the property worth defaulting to, so
    it is the default here and on the voice path both.

    Sarvam previously took priority whenever a key was present, on the argument that 112
    calls in India are Hinglish and code-switched — which is true, and it is genuinely
    built for that. But nothing in this repo measures it against the local model:
    `mtp2_eval/ab_extract_results.json` compares two PROMPTS on the local model, not two
    models. An unmeasured preference is not worth sending emergency-call text to another
    company by default, so Sarvam is now a deliberate choice (`allow_cloud`) that the
    screen always names.

    Cloud engines still answer when there is no local model, so the app keeps working
    without Ollama — but their labels say `cloud`, never `offline`.
    """
    if allow_cloud and sarvam_llm.available():
        return "sarvam", "Sarvam AI (Hinglish, cloud)"
    if ollama_model_available("gemma3:7b"):
        return "gemma3_7b", local_model_label("gemma3_7b")
    if gemini_live_available():
        return "gemini_flash_2_5", "Gemini (cloud)"
    if sarvam_llm.available():
        return "sarvam", "Sarvam AI (Hinglish, cloud)"
    return None, None


def _cloud_opt_in(key: str) -> bool:
    """Offer the cloud model as a deliberate choice, never as a silent default."""
    if not sarvam_llm.available():
        return False
    on = st.checkbox(
        "☁️ Use Sarvam AI instead — better at Hinglish, but sends the call text off this computer",
        value=False, key=f"cloud_{key}",
        help="Sarvam is built for Hinglish and code-switched Indian speech. Turning it on "
             "sends the words of this call to Sarvam's servers. Left off, everything stays "
             "on this machine.")
    if on:
        st.warning("☁️ This call's text will be sent to Sarvam's servers. Fine for demo and "
                   "synthetic calls — not for real caller data.")
    return on


def _show_incident_and_dispatch(extracted: dict):
    st.markdown("##### 📋 Extracted incident")
    cols = st.columns(len(REQUIRED_FIELDS))
    for col, f in zip(cols, REQUIRED_FIELDS):
        col.metric(f"{FIELD_ICONS[f]} {f}", fmt_val(extracted.get(f)))
    st.markdown("##### 🚑 Recommended dispatch")
    d = rule_based_dispatch(extracted)
    r1, r2, r3 = st.columns(3)
    r1.metric("🚑 Ambulance", d["ambulance"])
    r2.metric("🚓 PCR", d["pcr"], help=PCR_HELP)
    r3.metric("🚒 Fire engine", d["fire_engine"])


def section_type():
    st.markdown('<div class="sec">⌨️ Describe an emergency (type it)</div>',
                unsafe_allow_html=True)
    eng, eng_label = _live_engine(_cloud_opt_in("type"))
    if eng is None:
        st.warning("No live model available — start Ollama (`ollama run gemma3:7b`) "
                   "or add a GEMINI_API_KEY to .env.")
        return
    where = ("Nothing leaves this computer." if eng == "gemma3_7b"
             else "☁️ This engine runs in the cloud — the call text leaves this computer.")
    st.caption(f"⌨️ Type what's happening → **{eng_label}** reads it and extracts the incident "
               f"→ dispatch. {where}")
    text = st.text_area(
        "What's the emergency?",
        placeholder="e.g. There's a car accident on the highway near exit 12, two people "
                    "are injured and one is bleeding badly.",
        height=110, key="type_input")
    if st.button("▶️  Process", type="primary", width="stretch"):
        if not text or len(text.split()) < 3:
            st.error("Please type a full sentence describing the emergency.")
            st.session_state.pop("typed", None)
        else:
            try:
                with st.spinner(f"Reading the incident ({eng_label})…"):
                    extracted = extract_from_text(text, eng)
                st.session_state.typed = {"text": text, "extracted": extracted}
            except Exception as exc:  # noqa: BLE001
                st.error(f"Processing failed: {exc}")
    rec = st.session_state.get("typed")
    if rec:
        st.divider()
        st.markdown("##### 📝 You reported")
        st.markdown(f'<div class="summary-box">🗣️ {html.escape(rec["text"])}</div>',
                    unsafe_allow_html=True)
        _clarifying_questions(rec, eng, eng_label)
        _show_incident_and_dispatch(rec["extracted"])
        st.caption("🛰️ Live: read and understood by the local model just now.")


_TRANSFER_TITLE = {
    "caller_asked":         "📞 The caller asked to speak to a person",
    "not_understood":       "❓ The AI could not understand this call",
    "unsupported_language": "🌐 The call is in a language the AI does not answer in",
    "repeat_caller":        "🔁 The caller has rung again about a dispatched incident",
    "stalled":              "⏳ The AI stopped making progress",
    "location_unconfirmed": "📍 The location could not be confirmed",
}


def _render_transfer(d) -> None:
    """The hand-back screen. What the operator picking up this call needs to see.

    It leads with WHY, because an operator who does not know why the machine gave up
    starts by re-asking everything the caller has already answered — which is the version
    of a transfer that makes the caller worse off than no automation at all.
    """
    st.error(f"### {_TRANSFER_TITLE.get(d.code, '🔔 Transferring to a human operator')}\n\n"
             f"**{d.reason}**")
    known = {k: v for k, v in d.carry_over.items()
             if v not in (None, "", [], "unknown", "unknown/none")}
    if known:
        st.markdown("##### 🤝 Handed over to the operator")
        def _fmt(v):
            # Lists reach here as hazards and questions_asked. `str(['traffic'])` puts
            # Python list syntax on an operator's screen mid-emergency; join them.
            return ", ".join(str(x) for x in v) if isinstance(v, (list, tuple)) else str(v)

        rows = "".join(
            f"<div><b>{html.escape(str(k).replace('_', ' ').title())}:</b> "
            f"{html.escape(_fmt(v))}</div>" for k, v in known.items())
        st.markdown(f'<div class="summary-box">{rows}</div>', unsafe_allow_html=True)
        st.caption("The AI stops asking questions here. Everything it established is "
                   "carried over so the operator does not restart the call from nothing.")
    else:
        st.caption("The AI established nothing usable — the operator starts fresh.")


def _clarifying_questions(rec: dict, eng: str, eng_label: str,
                          state_key: str = "typed", base_key: str = "text",
                          allow_voice: bool = False) -> None:
    """The agent asks for what it still doesn't know — one question at a time.

    WHICH question is decided by `question_planner` from the fields that are still empty,
    never by the model. That is the same rule that keeps the LLM away from the ambulance:
    the model supplies language, a deterministic policy supplies decisions. Left to choose
    for itself, the local model asked for the address four times running and never asked
    whether anyone was hurt.

    Every answer is appended to the transcript and the incident is re-extracted, so the
    operator watches the agent's understanding improve as the caller talks — which is the
    whole point of a call-taker.
    """
    rec.setdefault("asked", [])
    rec.setdefault("qa", [])            # (slot, question, answer)
    base = rec[base_key]

    # Evidence is the caller's words ONLY — see question_planner.transcript_for_extraction.
    evidence = question_planner.transcript_for_extraction(
        base, [(s, a) for s, _q, a in rec["qa"]])

    if rec["qa"]:
        st.markdown("##### 💬 The agent asked")
        for _s, q, a in rec["qa"]:
            st.markdown(f'<div class="summary-box">🎧 <b>{html.escape(q)}</b><br>'
                        f'🗣️ {html.escape(a)}</div>', unsafe_allow_html=True)

    # STAGE 2: before asking anything else, decide whether this call still belongs to the
    # AI. Deterministic, and checked every turn — a call can become a human's partway
    # through, which is the only way "quickly pass on to the operator" means anything.
    decision = handoff.assess(
        rec.get("extracted"),
        evidence,
        asked=set(rec["asked"]),
        language=rec.get("language", ""),
        needs_location_confirmation=bool(rec.get("needs_location_confirmation")),
        prior_calls=int(rec.get("prior_calls", 0)),
        prior_call_dispatched=bool(rec.get("prior_call_dispatched")),
    )
    if decision.transfer:
        _render_transfer(decision)
        return

    slot = question_planner.next_slot(rec["extracted"], evidence, set(rec["asked"]))
    if slot is None:
        if rec["qa"]:
            st.success("✅ The agent has what it needs — no further questions.")
        return

    q = question_planner.question_for(slot)
    n = len(rec["qa"])
    st.markdown("##### ❓ The agent needs one more thing")
    st.info(f"🎧 **{q}**")
    st.caption("The agent chose this question because that field is still unknown — "
               "a deterministic rule, not the model's whim.")

    def _commit(answer: str) -> None:
        rec["qa"].append((slot, q, answer))
        rec["asked"].append(slot)
        pairs = [(s, a) for s, _q, a in rec["qa"]]
        new_evidence = question_planner.transcript_for_extraction(base, pairs)

        # DO NOT re-run the model here. Everything a clarifying answer can change is
        # derived from the transcript in `post_process`, in code, not by the model:
        # `_pin_type` re-reads the incident type from evidence, `_escalate` the severity,
        # `_reported_hazards` the hazards, `_parse_victims` the count, `_read_emotion` the
        # caller's composure, `_injured` whether anyone is hurt. The model's contribution
        # is its reading of the OPENING call, and that has not changed — so re-asking it
        # costs a full round-trip (~15s on Sarvam, which reasons for ~5,500 characters
        # before answering) to be told the same thing.
        #
        # Three questions used to mean three of those round-trips: about a minute of dead
        # air on an emergency line. Silence is not a neutral cost here — a caller who
        # thinks the line has gone dead hangs up and redials, which is the exact behaviour
        # `handoff.assess` then has to treat as a distressed repeat caller.
        raw = (rec.get("extracted") or {}).get("_raw")
        if raw:
            ex = extract_v2.post_process(raw, new_evidence)
            ex["_raw"] = raw
            # The stored reading predates these answers, so its victim count is STALE —
            # and `_parse_victims` treats a model-supplied number as the floor, which caps
            # the result at the old value. Measured: a caller who answered "two people"
            # came back as 1, because the opening call had only said "some people are
            # hurt". Re-derive from the transcript (still gated by the harm cue, so a
            # brawl is not counted as casualties) and keep the HIGHER of the two.
            # Raising a casualty count over-dispatches; lowering one under-dispatches,
            # and those are not symmetric.
            fresh = extract_v2._parse_victims(None, new_evidence)
            def _n(v):
                return int(re.sub(r"[^0-9]", "", str(v or "0")) or 0)
            if _n(fresh) > _n(ex.get("victims")):
                ex["victims"] = str(_n(fresh))
        else:
            # No stored reading (an older session, or an engine that did not keep one).
            # Fall back to the model rather than guess.
            with st.spinner(f"Re-reading the call ({eng_label})…"):
                ex = extract_from_text(new_evidence, eng)
        # The caller answered the question directly — that answer wins for its own field.
        rec["extracted"] = question_planner.apply_answers(ex, pairs)
        st.session_state[state_key] = rec
        st.rerun()

    if allow_voice:
        # She is testing by SPEAKING, so let her answer by speaking. Same Whisper path.
        reply_audio = st.audio_input("🎤 Answer out loud", key=f"clar_aud_{slot}_{n}")
        if reply_audio is not None and st.button("↩️  Send spoken answer",
                                                 key=f"ansaud_{slot}_{n}"):
            try:
                with st.spinner("Transcribing your answer…"):
                    # Same language the caller chose for the call itself — a follow-up
                    # answer is the same person still speaking.
                    spoken = transcribe_audio(
                        reply_audio.getvalue(),
                        language=LANGUAGES.get(st.session_state.get("asr_lang"), "hi"))
                if is_junk_transcript(spoken):
                    st.error("Couldn't make that out — try again, or type it below.")
                else:
                    _commit(spoken.strip())
            except Exception as exc:  # noqa: BLE001
                st.error(f"Could not process the spoken answer: {exc}")

    ans = st.text_input("Your answer" + (" (or type it)" if allow_voice else ""),
                        key=f"clar_{slot}_{n}",
                        placeholder="Answer as the caller would…")
    c1, c2 = st.columns([1, 1])
    if c1.button("↩️  Answer", key=f"ans_{slot}_{n}"):
        if ans.strip():
            try:
                _commit(ans.strip())
            except Exception as exc:  # noqa: BLE001
                st.error(f"Re-extraction failed: {exc}")
    if c2.button("⏭️  Skip — dispatch now", key=f"skip_{slot}_{n}"):
        # The operator can always overrule the agent and dispatch on what it has.
        rec["asked"].append(slot)
        st.session_state[state_key] = rec
        st.rerun()


def section_record():
    st.markdown('<div class="sec">🎤 Speak a call (live voice)</div>', unsafe_allow_html=True)
    backend, problems = whisper_status()
    if backend is None:
        py = r".venv\Scripts\python.exe" if os.name == "nt" else ".venv/bin/python"
        blocked = any("Application Control policy" in v for v in problems.values())
        if blocked:
            # Telling someone to pip install a package they already have is worse
            # than saying nothing, so name the real cause.
            st.warning(
                "**Voice input is blocked by Windows, not missing.** Both speech "
                "backends are installed, but Smart App Control is refusing to load "
                "their unsigned binaries.\n\n"
                "Sample calls and typed calls work normally — only the microphone "
                "path is affected. To allow it, turn off Smart App Control in "
                "**Windows Security → App & browser control**. Note that this is "
                "permanent: Windows cannot re-enable it without a system reset.")
        else:
            st.warning(
                "Voice input needs a speech backend. Install one into the venv:\n\n"
                f"```\n{py} -m pip install faster-whisper\n```")
        with st.expander("What exactly failed"):
            for name, why in problems.items():
                st.markdown(f"- `{name}` — {why}")
        return
    # Same engine policy as the typed path: local first, cloud only if asked for.
    eng, eng_label = _live_engine(_cloud_opt_in("record"))
    if eng is None:
        st.warning("No live model available — start Ollama (`ollama run gemma3:7b`) "
                   "or add a GEMINI_API_KEY to .env.")
        return

    where = ("Nothing leaves this computer." if eng == "gemma3_7b"
             else "☁️ The transcript leaves this computer — Whisper still runs locally.")
    st.caption(f"🎙️ Your voice → **Whisper** transcribes (local) → **{eng_label}** extracts "
               f"the incident → dispatch. {where}")
    lang_label = st.radio(
        "Language you will speak",
        list(LANGUAGES), horizontal=True, key="asr_lang",
        help="Whisper decodes the whole call in whichever language it is told. Left to "
             "guess, a Hinglish sentence full of English place names ('Rajeev Chowk', "
             "'scooty') is often read as English, and every Hindi word then comes back "
             "as an English word that sounds vaguely like it. Naming the language "
             "prevents that.")
    asr_lang = LANGUAGES[lang_label]

    mic_tab, file_tab = st.tabs(["🎤 Record with microphone", "📁 Upload an audio file"])
    with mic_tab:
        audio = st.audio_input("Tap to record, describe the emergency, tap again to stop")
        st.caption(
            "Seeing “An error has occurred, please try again.”? That is the browser "
            "refusing microphone access, not this app. Click the padlock / 🎤 icon in "
            "the address bar and allow the mic for localhost, then reload — or just "
            "use the upload tab, which needs no permission at all.")
    with file_tab:
        upload = st.file_uploader("Pick a recording of a call",
                                  type=AUDIO_UPLOAD_TYPES)
        st.caption(f"Works on any machine — no microphone and no browser permission "
                   f"needed. Accepts {', '.join(AUDIO_UPLOAD_TYPES)}. Record on your "
                   f"phone and drop the file here if you like.")

    # Whichever tab produced audio wins; a live recording takes precedence.
    if audio is not None:
        src_bytes, src_name = audio.getvalue(), "recording.wav"
    elif upload is not None:
        src_bytes, src_name = upload.getvalue(), upload.name
    else:
        st.info("Try saying: “There's a car accident on the highway, two people are injured.”")
        return

    if st.button("▶️  Transcribe & process", type="primary", width="stretch"):
        try:
            with st.spinner("Transcribing your audio (local, on this machine)…"):
                transcript = transcribe_any(src_bytes, src_name, language=asr_lang)
            if is_junk_transcript(transcript):
                st.error("Couldn't make out a clear emergency — record again, speaking a "
                         "full sentence a bit louder / closer to the mic.")
                st.session_state.pop("rec", None)
                return
            with st.spinner(f"Extracting the incident ({eng_label})…"):
                extracted = extract_from_text(transcript, eng)
            st.session_state.rec = {"transcript": transcript, "extracted": extracted}
        except Exception as exc:  # noqa: BLE001
            st.error(f"Audio processing failed: {exc}")

    rec = st.session_state.get("rec")
    if rec:
        st.divider()
        st.markdown("##### 📝 Transcript (Whisper, from your audio)")
        st.markdown(f'<div class="summary-box">🎙️ {html.escape(rec["transcript"])}</div>',
                    unsafe_allow_html=True)
        # The agent asks for what the caller left out — and she can answer OUT LOUD.
        _clarifying_questions(rec, eng, eng_label, state_key="rec",
                              base_key="transcript", allow_voice=True)
        st.markdown("##### 📋 Extracted incident")
        cols = st.columns(len(REQUIRED_FIELDS))
        for col, f in zip(cols, REQUIRED_FIELDS):
            col.metric(f"{FIELD_ICONS[f]} {f}", fmt_val(rec["extracted"].get(f)))
        st.markdown("##### 🚑 Recommended dispatch")
        d = rule_based_dispatch(rec["extracted"])
        r1, r2, r3 = st.columns(3)
        r1.metric("🚑 Ambulance", d["ambulance"])
        r2.metric("🚓 PCR", d["pcr"], help=PCR_HELP)
        r3.metric("🚒 Fire engine", d["fire_engine"])
        st.caption("🛰️ Live: your speech was transcribed and understood by real models "
                   "just now — nothing pre-recorded.")


def section_results_expander():
    with st.expander("📊 Original 80-combination study — SIMULATED, superseded"):
        try:
            df = get_results()
        except FileNotFoundError:
            st.info("Evaluation result files not found in call_agent_system/results/.")
            return
        # This block used to be captioned "Real MTP-2 study". It is not real: no model was
        # ever called. The figures come from calibrated profiles that PERTURB the ground
        # truth, so a ~96% accuracy sits on screen contradicting what we actually
        # measure — and a reader has no way to tell which to believe. Numbers a viewer
        # cannot distinguish from measurements must be labelled where they are DISPLAYED,
        # not only in a report they may never open.
        st.error(
            "**These numbers are SIMULATED — no model was called.** They come from "
            "calibrated profiles that perturb the ground truth, and they are optimistic. "
            "The real, measured figures for this pipeline "
            "(mtp2_eval/e2e_v2_report.json, dialogue_responsive_report.json) are:\n\n"
            "- **Agent 1 (extraction):** 0.814 field accuracy (lenient) on live "
            "ASR-degraded calls, local Gemma-3 1B\n"
            "- **Agent 2 (dispatch):** 1.000 service-F1 on a perfect incident, **0.941 "
            "F1 / 0.867 exact-set end-to-end** on live extraction\n"
            "- **Whole system:** **0.433 end-to-end task success** on scripted calls, "
            "**0.567** when the agent can ask clarifying questions\n\n"
            "Also: TTS cannot affect accuracy, so the '80 combinations' contain only 20 "
            "distinct accuracy cells. Kept below as the original submitted artifact."
        )
        best = df.sort_values("task_success_rate", ascending=False).iloc[0]
        k1, k2, k3 = st.columns(3)
        k1.metric("🏆 Best combo TSR (simulated)", f"{best['task_success_rate']:.1%}",
                  help=best["combo"])
        k2.metric("Best accuracy (simulated)", f"{best['accuracy_overall']:.1%}")
        k3.metric("Combinations", len(df))
        top = df.sort_values("task_success_rate", ascending=False).head(10)
        chart = (alt.Chart(top).mark_bar(cornerRadiusEnd=4)
                 .encode(x=alt.X("task_success_rate:Q", title="Task Success Rate"),
                         y=alt.Y("combo:N", sort="-x", title=None),
                         color=alt.Color("llm:N", title="LLM",
                                         scale=alt.Scale(scheme="tableau10")),
                         tooltip=["combo",
                                  alt.Tooltip("task_success_rate:Q", format=".3f"),
                                  alt.Tooltip("accuracy_overall:Q", format=".3f")])
                 .properties(height=320, title="Top 10 combinations by Task Success Rate"))
        st.altair_chart(chart, width="stretch")


# --------------------------------------------------------------------------
# Main — single guided page
# --------------------------------------------------------------------------
def main():
    header()
    calls = get_calls()

    source = st.radio("Call source",
                      ["📞 Sample call", "⌨️ Type your own", "🎤 Record your own"],
                      horizontal=True, label_visibility="collapsed")

    if source.startswith("🎤"):
        section_record()
    elif source.startswith("⌨️"):
        section_type()
    else:
        section_configure(calls)
        st.divider()
        if "trace" not in st.session_state:
            st.info("👆 Configure the pipeline and press **Run call** to see it work end to end.")
        else:
            section_results()
            st.divider()
            section_dispatch()
            st.divider()
            d = section_unit_assignment()
            if d is not None:
                st.divider()
                section_prearrival(d)
            st.divider()
            section_baseline()

    st.divider()
    section_results_expander()
    st.caption("PSAP · MTP-2 call agent (ASR × LLM × TTS) → MTP-1 dispatch → "
               "coverage optimizer (which unit, from which base) · "
               "demo calls are illustrative samples; study numbers are the real results.")


if __name__ == "__main__":
    main()
