"""Sarvam Saarika as the Call Agent's EAR — opt-in, and off unless you say so.

    sarvam_asr.enabled()              -> bool           is this switched on
    sarvam_asr.status()               -> (bool, str)    on/off, and why, for an operator
    sarvam_asr.transcribe(wav_bytes)  -> str | None     the caller's words, or None

WHY THIS EXISTS
---------------
Whisper `small` cannot hear Hindi well enough to dispatch on. Measured on the live
console, 9 August 2026:

    said "दो लोग घायल हैं"   heard "तो लोग गायल है"
    said "चांदनी चौक"         heard "तुज़गे है यह आई चान्दिनी चोएग"

`दो` -> `तो` is a single consonant and it is the entire number. `_known_victims` refuses
a victim count the caller did not say — the extractor invents `victims=1` for calls in
which nobody mentions a person — so a mangled number reads as no answer at all and the
agent asks again. The operator experiences this as the system not believing them.

`small` is not a quality choice. `asr.py` says so directly: it is the largest model that
fits beside Gemma on a 7.4 GB machine, `base` was worse ("scooty aur gaadi bhid gaye" ->
"choper a kardi and x kuti bheda Gaye hai"), and `medium` — which that file calls "much
better on Indian languages" — does not fit. Pinning `language="hi"` makes it worse, not
better; that is what produces the repeated-token loops (`बचाओ` x28), and it is documented
at length in `asr.py`.

So the ceiling here is memory, and no amount of tuning moves it. Sarvam's models are
trained for Indian languages and the work has already been done.

WHAT LEAVES THE MACHINE — READ THIS BEFORE SWITCHING IT ON
-----------------------------------------------------------
The caller's VOICE. Not two coordinates like `road_eta`, not one call's text like
`sarvam_llm` — the raw audio of a person in an emergency, which may carry their name,
their address and their medical condition in their own voice.

That is the largest departure from "runs entirely on this machine" in this repository, so
it follows the same rule the other two do, more strictly: opt-in, OFF unless switched on,
and the screen says when it is on and what that means.

    PSAP_SARVAM_ASR=1        switch it on (needs SARVAM_API_KEY)
    PSAP_SARVAM_ASR_MODEL    default "saaras:v3"
    PSAP_SARVAM_ASR_LANG     default "unknown" (auto-detect; "hi-IN" to pin Hindi)
    PSAP_SARVAM_ASR_TIMEOUT  seconds before giving up (default 12)

India's DPDP Act makes this a live question for medical data. For a real deployment the
local Whisper path is the fallback and stays the default.

FAILURE IS NEVER FATAL
----------------------
Every failure returns None and `asr.py` transcribes locally instead. A caller must not
lose their dispatch because an API was slow, rate-limited or down. Nothing here raises.
This is the same contract `road_eta` keeps, for the same reason, and the opposite of the
one `coverage-optimizer/road_matrix.py` keeps — there, silence corrupts a matrix nobody
reads; here, a fallback is always available and always correct.
"""
from __future__ import annotations

import json
import os
import threading
import urllib.error
import urllib.request
import uuid
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

URL = os.environ.get("SARVAM_ASR_URL", "https://api.sarvam.ai/speech-to-text")
MODEL = os.environ.get("PSAP_SARVAM_ASR_MODEL", "saaras:v3")
# "unknown" asks Sarvam to detect. Pinning hi-IN is available and deliberately NOT the
# default: a 112 line in Delhi takes Hindi and English, often inside one sentence, and
# `asr.py` records at length what pinning the wrong language costs.
LANGUAGE = os.environ.get("PSAP_SARVAM_ASR_LANG", "unknown")
TIMEOUT = float(os.environ.get("PSAP_SARVAM_ASR_TIMEOUT", "12"))

# The REST endpoint is documented for clips under 30 seconds. 30 s of 16 kHz 16-bit mono
# is ~960 KB; the ceiling is set well above that so a slightly longer or higher-rate clip
# still goes, and an obviously oversized one is refused here rather than after the upload.
MAX_UPLOAD_BYTES = 8 * 1024 * 1024

_KEY_CACHE: dict[str, str | None] = {}
_LOCK = threading.Lock()

# After this many consecutive failures, stop trying for the rest of the process. An API
# that is down stays down for the length of a demo, and paying a 12-second timeout on
# every turn turns one outage into a console that feels broken. Same guard as road_eta.
_MAX_FAILS = 3
_fails = 0


def _load_env() -> None:
    """Read .env the way `sarvam_llm` does, so one key serves both adapters."""
    for p in (REPO_ROOT / ".env", REPO_ROOT / "call-agent" / ".env"):
        if p.exists():
            try:
                for line in p.read_text(encoding="utf-8").splitlines():
                    line = line.strip()
                    if line and not line.startswith("#") and "=" in line:
                        k, v = line.split("=", 1)
                        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
            except OSError:
                pass


def api_key() -> str | None:
    if "k" not in _KEY_CACHE:
        _load_env()
        _KEY_CACHE["k"] = os.environ.get("SARVAM_API_KEY") or None
    return _KEY_CACHE["k"]


def enabled() -> bool:
    """Switched on AND able to run. Both, because either alone is a broken promise.

    Unlike `road_eta`, a configured endpoint is NOT taken as consent. There is no
    self-hosted Saarika to point at, so every use of this sends a caller's voice to a
    third party — there is no configuration that makes that a local operation, and
    therefore nothing that can stand in for someone deciding to allow it.
    """
    if os.environ.get("PSAP_SARVAM_ASR", "").strip().lower() not in {"1", "true", "yes", "on"}:
        return False
    return bool(api_key())


def status() -> tuple[bool, str]:
    """(on, why) — written to be shown to an operator verbatim."""
    if os.environ.get("PSAP_SARVAM_ASR", "").strip().lower() not in {"1", "true", "yes", "on"}:
        return False, ("off — speech is transcribed by Whisper on this machine and no "
                       "audio leaves it. Set PSAP_SARVAM_ASR=1 to send call AUDIO to "
                       "Sarvam instead, which hears Hindi far better.")
    if not api_key():
        return False, ("on, but no SARVAM_API_KEY was found, so Whisper is being used. "
                       "Put SARVAM_API_KEY in .env at the repo root.")
    if _fails >= _MAX_FAILS:
        return False, (f"on, but Sarvam failed {_fails} times and was given up on for "
                       f"this session. Whisper is transcribing locally.")
    return True, (f"on — call AUDIO is being sent to Sarvam ({MODEL}) for transcription. "
                  f"The caller's voice leaves this machine. Whisper remains the fallback.")


def _multipart(wav_bytes: bytes) -> tuple[bytes, str]:
    """Build a multipart/form-data body by hand.

    `urllib` rather than `requests`, so this adapter adds no dependency the rest of the
    frontend does not already have — `sarvam_llm` made the same choice.
    """
    boundary = f"----psap{uuid.uuid4().hex}"
    parts: list[bytes] = []

    def field(name: str, value: str) -> None:
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n"
            f"{value}\r\n".encode())

    field("model", MODEL)
    if LANGUAGE:
        field("language_code", LANGUAGE)
    parts.append(
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; "
        f"filename=\"call.wav\"\r\nContent-Type: audio/wav\r\n\r\n".encode())
    parts.append(wav_bytes)
    parts.append(f"\r\n--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def _post_audio(wav_bytes: bytes, key: str) -> dict:
    """POST the clip and return the parsed JSON. Raises; `transcribe` catches.

    Separated out so the tests can drive every failure path without a network.
    """
    body, content_type = _multipart(wav_bytes)
    req = urllib.request.Request(URL, data=body, headers={
        "Content-Type": content_type,
        # Sarvam has used both header styles across API versions; send both so a rotation
        # on their side does not silently 401 us. `sarvam_llm` does the same.
        "api-subscription-key": key,
        "Authorization": f"Bearer {key}",
    })
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def transcribe(wav_bytes: bytes) -> str | None:
    """The caller's words, or None — and None is an ordinary answer, not an error.

    None means "use Whisper", which is always available and always correct enough to
    take the call. Every path out of here that is not a real transcript is None.
    """
    global _fails
    if not enabled() or _fails >= _MAX_FAILS:
        return None
    if not wav_bytes or len(wav_bytes) > MAX_UPLOAD_BYTES:
        # Not counted as a failure: the clip is wrong, the API is not.
        return None
    key = api_key()
    if not key:
        return None

    text: str | None = None
    try:
        body = _post_audio(wav_bytes, key)
        if isinstance(body, dict):
            got = body.get("transcript")
            if isinstance(got, str) and got.strip():
                text = got.strip()
    except Exception:                                    # noqa: BLE001 — never fatal
        text = None

    with _LOCK:
        if text is None:
            _fails += 1
        else:
            _fails = 0
    return text


def reset() -> None:
    """Forget the failure count and the cached key. For tests."""
    global _fails
    with _LOCK:
        _fails = 0
    _KEY_CACHE.clear()


def smoke_test(wav_path: str) -> None:
    """Send ONE real clip and print what came back. For a human, not for the suite.

        python call-agent/frontend/sarvam_asr.py path/to/clip.wav

    The gate test never touches the network; whether Sarvam actually hears your Hindi
    better than Whisper is a measurement you make with your own voice.
    """
    on, why = status()
    print(f"  status: {why}")
    if not on:
        return
    data = Path(wav_path).read_bytes()
    print(f"  sending {len(data):,} bytes ...")
    got = transcribe(data)
    print(f"  sarvam  -> {got!r}")
    try:
        import asr
        print(f"  whisper -> {asr.transcribe_wav(data)!r}")
    except Exception as exc:                             # noqa: BLE001
        print(f"  whisper -> unavailable ({type(exc).__name__}: {exc})")


if __name__ == "__main__":
    import sys
    if len(sys.argv) != 2:
        print(__doc__)
        raise SystemExit("usage: python sarvam_asr.py path/to/clip.wav")
    smoke_test(sys.argv[1])
