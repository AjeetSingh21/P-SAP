"""The live call console's server — static files plus four endpoints.

    call-agent\\.venv\\Scripts\\python.exe -m uvicorn console.server:app --port 8600

then open http://localhost:8600.

Everything behind these endpoints is the real chain: local Whisper, the v2 extractor on
the local Gemma, the deterministic question planner, the learned dispatch policy and the
coverage optimizer's own build artifacts. Nothing is scripted and nothing is mocked, so
when a dependency is missing the console says so rather than papering over it — which is
what `/api/health` is for.

Sessions live in a plain dict. This is a single-user local demo; there is nothing to
scale and nothing to persist, and a database would only obscure that.
"""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

from fastapi import FastAPI, File, Form, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel

HERE = Path(__file__).resolve().parent
FRONTEND = HERE.parent / "frontend"
STATIC = HERE / "static"
for _p in (str(HERE), str(FRONTEND)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

try:                                   # uvicorn console.server:app
    from . import session as call_session
except ImportError:                    # python console/server.py
    import session as call_session      # type: ignore[no-redef]

import asr                              # noqa: E402
import dispatch_policy                  # noqa: E402
import fleet_dispatcher as fleet        # noqa: E402

# This machine has 7.4 GB of RAM and Ollama holds Gemma resident at ~2.7 GB, so a turn
# runs in roughly 1 GB. Whisper's ~400 MB is dead weight from the moment the transcript
# exists — and the very next thing a turn does is call Gemma, which is when the box is
# tightest. Hand the weights back at that boundary instead of holding them across the
# whole call. Costs about 3 s to reload on the next utterance; that is a good trade here
# and nowhere near the 60 s the contended path was taking.
#
# Only the console does this. The Streamlit app keeps its model resident, which is right
# for a long-lived page that transcribes now and then.
asr.set_low_memory_mode(True)

app = FastAPI(title="PSAP live call console", docs_url=None, redoc_url=None)


# ---------------------------------------------------------------------------
# Static files
# ---------------------------------------------------------------------------
# The page itself is built separately. Until it exists this still has to start and answer
# /api/health — a server that refuses to boot because a stylesheet is missing tells you
# nothing about the pipeline you were trying to check.
_PLACEHOLDER = """<!doctype html>
<title>PSAP live call console</title>
<h1>PSAP live call console</h1>
<p>The browser UI has not been installed yet — <code>console/static/index.html</code>
is missing. The server itself is running: try
<a href="/api/health">/api/health</a>.</p>
"""


# Nothing here was sending cache headers, so the browser applied its own heuristic and
# happily reused app.js across restarts. The failure that costs you an afternoon: the
# server is patched, the page is reloaded, and the OLD script runs — so a fix that is
# genuinely on disk appears not to work, and the next hour is spent debugging code the
# browser never executed. This is a single-user local console; there is nothing to gain
# from caching it and a great deal to lose.
_NO_CACHE = {"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
             "Pragma": "no-cache", "Expires": "0"}


@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    page = STATIC / "index.html"
    if page.is_file():
        return HTMLResponse(page.read_text(encoding="utf-8"), headers=_NO_CACHE)
    return HTMLResponse(_PLACEHOLDER, status_code=200, headers=_NO_CACHE)


@app.get("/static/{filename:path}")
def static_file(filename: str):
    # Resolve and confine to STATIC: a path with .. in it must not be able to read the
    # rest of the machine, however local this demo is.
    target = (STATIC / filename).resolve()
    if not str(target).startswith(str(STATIC.resolve())) or not target.is_file():
        return JSONResponse({"error": f"no such file: {filename}"}, status_code=404)
    return FileResponse(target, headers=_NO_CACHE)


# ---------------------------------------------------------------------------
# GET /api/health — every flag checked live, every false one explained
# ---------------------------------------------------------------------------
def _ollama_has(tag: str) -> tuple[bool, str]:
    try:
        with urllib.request.urlopen(f"{call_session.OLLAMA_HOST}/api/tags", timeout=3) as r:
            names = {m.get("name") for m in json.load(r).get("models", [])}
    except Exception as exc:                                   # noqa: BLE001
        return False, (f"Ollama did not answer on {call_session.OLLAMA_HOST} "
                       f"({type(exc).__name__}: {exc}). Start it with: ollama serve")
    if tag in names:
        return True, ""
    return False, (f"Ollama is running but has no {tag!r} model. Pull it with: "
                   f"ollama pull {tag}   (present: {', '.join(sorted(n for n in names if n)) or 'none'})")


@app.get("/api/health")
def health() -> dict:
    detail: dict[str, str] = {}

    whisper_ok, whisper_why = asr.available()
    if not whisper_ok:
        detail["whisper"] = whisper_why

    ollama_ok, ollama_why = _ollama_has(call_session.OLLAMA_MODEL)
    if not ollama_ok:
        detail["ollama"] = ollama_why

    optimizer_ok, optimizer_why = fleet.check_requirements()
    if not optimizer_ok:
        detail["optimizer"] = optimizer_why

    policy_ok = dispatch_policy.is_learned()
    if not policy_ok:
        detail["policy"] = dispatch_policy.source()

    return {
        "whisper": bool(whisper_ok),
        "ollama": bool(ollama_ok),
        "optimizer": bool(optimizer_ok),
        "policy": bool(policy_ok),
        "detail": detail,
    }


# ---------------------------------------------------------------------------
# POST /api/session — start a call
# ---------------------------------------------------------------------------
@app.post("/api/session")
def start_session() -> dict:
    sess = call_session.new_session()
    return {"session_id": sess.id, "agent_says": call_session.OPENING_LINE}


def _unknown_session(session_id: str) -> JSONResponse:
    return JSONResponse(
        {"error": f"Unknown session {session_id!r}. Start a call with POST /api/session."},
        status_code=404)


# ---------------------------------------------------------------------------
# POST /api/utterance — one turn, from audio
# ---------------------------------------------------------------------------
def _failed_turn(sess, message: str) -> dict:
    """A TurnResult the browser can render, for a turn that never got to run.

    The spec is explicit that a failed turn is reported in `error` and the call survives —
    never a 500. `run_turn` already honours that for anything raised INSIDE it; this is
    the same promise for the part of the request that happens out here, before it.
    """
    # Read through getattr: this shape belongs to session.py, and a turn that is already
    # failing must not fail a second time on an attribute that moved.
    try:
        evidence = sess.evidence()
    except Exception:                                          # noqa: BLE001
        evidence = ""
    return {
        "session_id": getattr(sess, "id", None),
        "transcript": "",
        "full_transcript": evidence,
        "incident": None,
        "slots": [],
        "agent_says": "Sorry — I did not catch that. Please say it again, "
                      "or type it instead.",
        "asked_slot": getattr(sess, "pending_slot", None),
        "done": bool(getattr(sess, "done", False)),
        "handoff": {"triggered": False, "reason": None},
        "dispatch": None,
        "stages": [],
        "error": message,
    }


@app.post("/api/utterance")
async def utterance(session_id: str = Form(...), audio: UploadFile = File(...)):
    sess = call_session.get_session(session_id)
    if sess is None:
        return _unknown_session(session_id)
    try:
        data = await audio.read()
    except Exception as exc:                                   # noqa: BLE001
        return _failed_turn(sess, f"The audio upload did not arrive intact "
                                  f"({type(exc).__name__}: {exc}).")
    if not data:
        return _failed_turn(sess, "The audio upload was empty — the microphone recorded "
                                  "nothing. Check the browser's microphone permission.")

    # Whisper is a long, blocking, CPU-bound call. Awaited directly on the event loop it
    # froze the WHOLE server for its duration — a slow transcription also stalled
    # /api/health, so the page's own status banner went dead exactly when something was
    # wrong and the operator most needed it. On a threadpool the loop stays responsive.
    try:
        return await run_in_threadpool(call_session.run_turn, sess, audio=data)
    except Exception as exc:                                   # noqa: BLE001
        # run_turn catches its own failures; this is the backstop for anything that
        # escapes it (a MemoryError killing the worker thread, say). Still not a 500.
        return _failed_turn(sess, f"{type(exc).__name__}: {exc}")


# ---------------------------------------------------------------------------
# POST /api/text — one turn, typed. Same pipeline, transcription skipped.
# ---------------------------------------------------------------------------
class TextTurn(BaseModel):
    session_id: str
    text: str


@app.post("/api/text")
def text_turn(body: TextTurn):
    sess = call_session.get_session(body.session_id)
    if sess is None:
        return _unknown_session(body.session_id)
    return call_session.run_turn(sess, text=body.text)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8600)
