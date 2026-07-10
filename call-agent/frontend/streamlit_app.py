"""
PSAP Call Agent — single-page guided demo.
==========================================

One clean top-to-bottom flow:

    1. Configure the pipeline (ASR + LLM + TTS) and run a sample 112/911 call
       through the *real* Call Agent backend (simulated or real-LLM mode).
    2. See the conversation and the structured incident the agent extracted.
    3. See the recommended dispatch (units to send).
    +  Optionally expand the full 80-combination evaluation study.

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

# --------------------------------------------------------------------------
# Display labels
# --------------------------------------------------------------------------
ASR_LABELS = {"deepgram_nova2": "Deepgram Nova-2", "whisper_large": "Whisper large-v3",
              "whisper_base": "Whisper base", "google_asr": "Google ASR"}
LLM_LABELS = {"gpt4o": "GPT-4o", "gemini_flash_2_5": "Gemini Flash 2.5",
              "gemma3_7b": "Gemma 3 (7B)", "llama2_7b": "Llama 2 (7B)",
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

    # Ambulance — driven by casualties, not just severity.
    ambulance = 0
    if "ambulance" in services or itype == "medical" or victims > 0:
        ambulance = min(max(1, victims), 4)
        if sev == "critical":
            ambulance = max(ambulance, 2)
    # Police (PCR) — crimes and anything the extractor flagged for police.
    pcr = (2 if high else 1) if ("police" in services or itype == "crime") else 0
    # Fire engine — only genuine fire/gas/explosion incidents (not every crash).
    fire_triggers = ("fire", "gas", "smoke", "explos", "burn")
    fire = (2 if high else 1) if (itype == "fire"
            or any(any(k in h for k in fire_triggers) for h in hazards)) else 0
    return {"ambulance": ambulance, "pcr": pcr, "fire_engine": fire}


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
def whisper_available() -> bool:
    try:
        import whisper  # noqa: F401
        return True
    except ImportError:
        return False


@st.cache_resource(show_spinner=False)
def get_whisper_model():
    import whisper
    return whisper.load_model("base.en")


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


def transcribe_audio(wav_bytes: bytes) -> str:
    return get_whisper_model().transcribe(_wav_to_16k_mono(wav_bytes),
                                          fp16=False)["text"].strip()


def extract_from_text(transcript: str, llm_key: str) -> dict:
    """Run the real LLM extractor on an arbitrary transcript (a recorded call),
    then clamp the incident type to a valid category."""
    ex = InformationExtractor(make_real_llm(llm_key, 42)).extract(transcript)
    ex["type"] = normalize_type(ex.get("type"), ex.get("hazards"), transcript)
    return ex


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
    }).encode()
    req = urllib.request.Request(f"{self._host}/api/generate", data=payload,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode())
    return data.get("response", "")


def make_real_llm(llm: str, seed: int):
    if llm == "gemini_flash_2_5":
        return _GeminiFixed(mode="real", seed=seed)
    inst = get_llm(llm, mode="real", seed=seed)
    if llm in OLLAMA_TAGS:            # local Ollama models -> force valid JSON
        import types
        inst._request = types.MethodType(_ollama_request_json, inst)
    return inst


def build_agent(asr, llm, tts, seed, real_llm=False):
    cfg = PipelineConfig(asr=asr, llm=llm, tts=tts, mode="simulated", seed=seed)
    agent = CallAgent(cfg)
    if real_llm:
        agent.extractor = InformationExtractor(make_real_llm(llm, seed))
    return agent


def run_call(asr, llm, tts, call, noisy, seed=42, real_llm=False):
    agent = build_agent(asr, llm, tts, seed, real_llm=real_llm)
    return agent.handle_call(clean_conversation=call.clean_conversation,
                             ground_truth=call.extracted_info,
                             call_id=call.call_id, noisy=noisy)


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
        st.caption(f"🛰️ **Live (local):** extraction runs on **{LLM_LABELS[llm]} via "
                   "Ollama** — no API key, no quota. (ASR/TTS simulated — calls are text.)")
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
            with st.spinner("Contacting Gemini live…" if real_llm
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


def _live_engine():
    """Pick a live extraction engine — prefer the local model (offline, no quota)."""
    if ollama_model_available("gemma3:7b"):
        return "gemma3_7b", "local Gemma-3"
    if gemini_live_available():
        return "gemini_flash_2_5", "Gemini"
    return None, None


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
    eng, eng_label = _live_engine()
    if eng is None:
        st.warning("No live model available — start Ollama (`ollama run gemma3:7b`) "
                   "or add a GEMINI_API_KEY to .env.")
        return
    st.caption(f"⌨️ Type what's happening → **{eng_label}** reads it and extracts the incident "
               "→ dispatch. Fully offline with the local model.")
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
        _show_incident_and_dispatch(rec["extracted"])
        st.caption("🛰️ Live: read and understood by the local model just now.")


def section_record():
    st.markdown('<div class="sec">🎤 Speak a call (live voice)</div>', unsafe_allow_html=True)
    if not whisper_available():
        pip = r".venv\Scripts\pip" if os.name == "nt" else ".venv/bin/pip"
        st.warning("Voice input needs Whisper. Install once in the venv:\n\n"
                   f"```\n{pip} install openai-whisper\n```")
        return
    # Pick a live extraction engine — prefer the local model (offline, no quota).
    if ollama_model_available("gemma3:7b"):
        eng, eng_label = "gemma3_7b", "local Gemma-3"
    elif gemini_live_available():
        eng, eng_label = "gemini_flash_2_5", "Gemini"
    else:
        st.warning("No live model available — start Ollama (`ollama run gemma3:7b`) "
                   "or add a GEMINI_API_KEY to .env.")
        return

    st.caption(f"🎙️ Your voice → **Whisper** transcribes (local) → **{eng_label}** extracts "
               "the incident → dispatch. Fully offline with the local model.")
    audio = st.audio_input("Tap to record, describe the emergency, tap again to stop")
    if audio is None:
        st.info("Try saying: “There's a car accident on the highway, two people are injured.”")
        return

    if st.button("▶️  Transcribe & process", type="primary", width="stretch"):
        try:
            with st.spinner("Transcribing your audio (local Whisper)…"):
                transcript = transcribe_audio(audio.getvalue())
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
    with st.expander("📊 Full evaluation study — all 80 ASR × LLM × TTS combinations"):
        try:
            df = get_results()
        except FileNotFoundError:
            st.info("Evaluation result files not found in call_agent_system/results/.")
            return
        st.caption(f"Real MTP-2 study — every combination scored on "
                   f"{int(df['n_calls'].max())} calls, 3 seeds.")
        best = df.sort_values("task_success_rate", ascending=False).iloc[0]
        k1, k2, k3 = st.columns(3)
        k1.metric("🏆 Best combo TSR", f"{best['task_success_rate']:.1%}", help=best["combo"])
        k2.metric("Best accuracy", f"{best['accuracy_overall']:.1%}")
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
        st.altair_chart(chart, use_container_width=True)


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
    section_results_expander()
    st.caption("PSAP Call Agent · MTP-1 (dispatch) + MTP-2 (ASR × LLM × TTS) · "
               "demo calls are illustrative samples; study numbers are the real results.")


if __name__ == "__main__":
    main()
