"""Hindi speech has to survive the ear before anything downstream can matter.

WHY THIS EXISTS
---------------
Measured on the live console, 9 August 2026, a real Hindi caller:

    said  : "दो लोग घायल हैं"          heard : "तो लोग गायल है"
    said  : "चांदनी चौक"                heard : "तुज़गे है यह आई चान्दिनी चोएग"
    said  : "बचाओ"                      heard : "बचाओ" x28   (a decode loop)

`दो` -> `तो` is one consonant, and it is the whole number. `_known_victims`
deliberately refuses a victim count the CALLER did not say — the extractor invents
victims=1 for calls where nobody mentions a person — so a mangled number reads as no
answer, and the agent asks again. The operator sees "not sure about what I say"; the
cause is that it genuinely did not hear it.

Whisper `small` is the largest model this 7.4 GB machine can hold beside Gemma, and
`asr.py` says plainly that it is what fits rather than what is good. Pinning
`language="hi"` makes it worse, not better — that is what produces the repeated-token
loops, and it is documented at length in `asr.py`.

Sarvam's Saarika models are built for Indian languages. This routes the audio there when
it is switched on, and falls back to Whisper the instant anything goes wrong.

WHAT THIS TEST DOES NOT DO
--------------------------
It never calls Sarvam. Every check below drives a stub, so the suite stays hermetic and
offline. Whether the remote transcription is actually BETTER is a measurement, not a gate —
it needs your voice and your key, and `sarvam_asr.smoke_test()` is there for that.

    call-agent\\.venv\\Scripts\\python.exe call-agent\\mtp2_eval\\sarvam_asr_test.py
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "frontend"))

import sarvam_asr  # noqa: E402

WAV = b"RIFF" + b"\x00" * 200          # never parsed by the stub


def with_env(**kv):
    saved = {k: os.environ.get(k) for k in kv}
    for k, v in kv.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    return saved


def restore(saved: dict):
    for k, v in saved.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


def main() -> int:
    fails: list[str] = []
    saved = with_env(PSAP_SARVAM_ASR=None, SARVAM_API_KEY="test-key-not-real")

    print("=" * 78)
    print("  1. OFF unless switched on — audio must not leave the machine by default")
    print("=" * 78)
    # The whole project's promise is that it runs on your machine. Sending a caller's
    # VOICE to a third party is the largest departure from that in the repository, larger
    # than road_eta's two coordinates, so it cannot be a default.
    ok = not sarvam_asr.enabled()
    if not ok:
        fails.append("enabled() is true with PSAP_SARVAM_ASR unset — audio would be "
                     "uploaded without anyone asking")
    print(f"  {'PASS' if ok else 'FAIL'}  key present, flag unset -> enabled={sarvam_asr.enabled()}")

    os.environ["PSAP_SARVAM_ASR"] = "1"
    ok_on = sarvam_asr.enabled()
    if not ok_on:
        fails.append("enabled() is false with the flag set and a key present")
    print(f"  {'PASS' if ok_on else 'FAIL'}  flag set, key present -> enabled={ok_on}")

    # Set EMPTY rather than popped. `api_key()` calls `_load_env()`, which reads the real
    # .env and uses `setdefault` — popping the variable just lets the machine's actual key
    # reappear, which is correct behaviour and makes "no key" untestable by deletion. An
    # empty value survives setdefault and reads as absent.
    os.environ["SARVAM_API_KEY"] = ""
    sarvam_asr._KEY_CACHE.clear()
    ok_nokey = not sarvam_asr.enabled()
    if not ok_nokey:
        fails.append("enabled() is true with no API key")
    print(f"  {'PASS' if ok_nokey else 'FAIL'}  flag set, no key -> enabled={sarvam_asr.enabled()}")
    os.environ["SARVAM_API_KEY"] = "test-key-not-real"
    sarvam_asr._KEY_CACHE.clear()

    print("\n" + "=" * 78)
    print("  2. the transcript is read out of the response")
    print("=" * 78)
    real_post = sarvam_asr._post_audio
    sarvam_asr._post_audio = lambda *a, **k: {  # type: ignore[assignment]
        "transcript": "दो लोग घायल हैं", "language_code": "hi-IN",
        "language_probability": 0.98}
    got = sarvam_asr.transcribe(WAV)
    ok_t = got == "दो लोग घायल हैं"
    if not ok_t:
        fails.append(f"transcribe returned {got!r}")
    print(f"  {'PASS' if ok_t else 'FAIL'}  {got!r}")

    print("\n" + "=" * 78)
    print("  3. EVERY failure returns None, so Whisper still gets the call")
    print("=" * 78)
    # This is the safety property. A caller must never lose their dispatch because a
    # third-party API was slow, rate-limited, down, or returned something unexpected.
    # `road_eta` makes the same choice for the same reason.
    cases = [
        ("network error", lambda *a, **k: (_ for _ in ()).throw(OSError("connection reset"))),
        ("HTTP 500", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("HTTP 500"))),
        ("no transcript key", lambda *a, **k: {"request_id": "x"}),
        ("empty transcript", lambda *a, **k: {"transcript": "   "}),
        ("transcript is not a string", lambda *a, **k: {"transcript": 42}),
        ("response is not a dict", lambda *a, **k: ["nope"]),
    ]
    for name, stub in cases:
        sarvam_asr._post_audio = stub  # type: ignore[assignment]
        try:
            got = sarvam_asr.transcribe(WAV)
            raised = None
        except Exception as exc:                          # noqa: BLE001
            got, raised = "<RAISED>", exc
        ok_c = got is None
        if not ok_c:
            fails.append(f"{name}: returned {got!r}"
                         + (f" and raised {raised!r}" if raised else ""))
        print(f"  {'PASS' if ok_c else 'FAIL'}  {name:28} -> {got!r}")

    print("\n" + "=" * 78)
    print("  4. audio too long for the REST endpoint is refused locally")
    print("=" * 78)
    # Sarvam's REST transcribe is documented for clips under 30 seconds. Uploading a
    # longer one wastes the round trip and the caller's time; better to fall straight
    # through to Whisper.
    sarvam_asr._post_audio = lambda *a, **k: {"transcript": "should never be reached"}
    huge = b"RIFF" + b"\x00" * (sarvam_asr.MAX_UPLOAD_BYTES + 1)
    got_h = sarvam_asr.transcribe(huge)
    ok_h = got_h is None
    if not ok_h:
        fails.append(f"oversized clip was uploaded anyway: {got_h!r}")
    print(f"  {'PASS' if ok_h else 'FAIL'}  {len(huge):,} bytes -> {got_h!r}")

    print("\n" + "=" * 78)
    print("  5. the operator-facing status says where the audio goes")
    print("=" * 78)
    sarvam_asr._post_audio = real_post  # type: ignore[assignment]
    # Check 3 deliberately drove six failures, which tripped the give-up counter. That is
    # the counter working; clear it so this check reads the ON string, not the outage one.
    sarvam_asr.reset()
    os.environ["SARVAM_API_KEY"] = "test-key-not-real"
    on, why = sarvam_asr.status()
    # An operator must be able to see, in words, that the caller's voice is leaving the
    # machine. "Sarvam" alone does not say that.
    ok_s = ("audio" in why.lower() or "voice" in why.lower()) and "sarvam" in why.lower()
    if not ok_s:
        fails.append(f"status() does not say audio leaves the machine: {why!r}")
    print(f"  {'PASS' if ok_s else 'FAIL'}  {why}")

    restore(saved)
    sarvam_asr._KEY_CACHE.clear()

    print("\n" + "=" * 78)
    if fails:
        print(f"  {len(fails)} FAILURE(S)")
        for f in fails:
            print(f"    - {f}")
        return 1
    print("  Off by default, reads the transcript, and never costs a caller their dispatch.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
