r"""THE LIVE CALL CONSOLE, DRIVEN OVER HTTP EXACTLY AS THE BROWSER DRIVES IT.

    call-agent\.venv\Scripts\python.exe console\console_test.py
    call-agent\.venv\Scripts\python.exe console\console_test.py --url http://localhost:8600

WHY THIS EXISTS
---------------
The console exists to prove one thing that no offline eval can prove: that the agent
KEEPS ASKING until it has every fact a dispatcher needs, and only then sends a vehicle.
`pipeline_test.py` proves the stages work when they are called in the right order — but it
calls them itself, in-process, in that order. It cannot catch a server that runs the same
stages and forgets to carry the `asked` set between turns, or one that answers `done: true`
on the first turn because nothing kept score. Those bugs live in the seam between the
browser and the pipeline, and the only way to see them is to be the browser.

So this test imports NOTHING from the project. It speaks HTTP and reads JSON, which means
it cannot be fooled by a module that behaves in-process and misbehaves behind the server,
and it holds the server to the contract in the design document rather than to its own
internals.

WHAT EACH CHECK IS GUARDING, IN THE REAL WORLD
----------------------------------------------
  health        A console that silently runs with Whisper missing looks identical to one
                that works, right up until the operator speaks and nothing happens. Every
                dependency reports itself, and anything false must say WHY.

  asks first    The load-bearing requirement. The call opens with "there has been a car
                crash on Ring Road" — no casualty count, no hazard. 60% of the dataset's
                real calls never state a casualty count, and how many people are hurt is
                what decides how many ambulances roll. An agent that dispatches off that
                opening has guessed at the number of injured people. It must ask.

  slots fill    Asking is not enough if the answer is thrown away. An earlier version of
                this pipeline asked the right question, got the right answer, and kept the
                mangled value the extractor had latched onto first.

  done +        The call must actually END. And when it ends, either a real assignment
  dispatch      comes out of the optimizer, or the console says plainly why it cannot —
                never a placeholder ETA. A made-up "7 minutes" on a dispatch card is worse
                than a blank one, because a blank one gets escalated to a human.

  asked once    `question_planner` promises each slot is asked at most once. That promise
                is not decoration: left to phrase its own agenda, the local model asked for
                the caller's address FOUR TIMES IN A ROW and never once asked whether
                anyone was hurt. The whole call was burned on the address.

  bad location  The mirror image, and the reason the two are tested together. Whisper heard
                "Karol Bagh" as "Carol Bogg"; the string looked fine, so the agent accepted
                it and the geo-engine matched it to a zone on the other side of Delhi at
                0.44 confidence. "Known" has to mean "we can route a vehicle there". A
                caller who says "a shop" has told the dispatcher nothing, and must be asked
                again — a human call-taker confirms an address they did not catch.

  audio         The typed path is a fallback. The console is a VOICE console, and the
                microphone leg has its own failure modes (sample rates, multipart encoding,
                a Whisper model that never loaded). Real synthesised speech goes in; the
                transcript must come back out.

Prints a summary table and exits non-zero if anything that ran failed, matching the house
style of `stress_test.py` and `provenance_test.py`.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

# The Windows console is cp1252 and this test prints the caller's words back verbatim.
# A UnicodeEncodeError in the line that REPORTS a result is not a failed assertion, it is
# a test that cannot be run on the machine it was written for. Make encoding a non-issue.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):        # already-wrapped or redirected stream
        pass

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent                            # call-agent/
VENV_PY = ROOT / ".venv" / "Scripts" / "python.exe"

try:
    import requests
except ImportError:                           # noqa: BLE001
    # Same reasoning as pipeline_test's preflight: a missing dependency should be the
    # FIRST thing the reader is told, with the interpreter that has it, not a traceback.
    print("This test cannot run: `requests` is missing from this Python.\n")
    print(f"  Python in use : {sys.executable}")
    print(f"  Project venv  : {VENV_PY}")
    print(f"  venv present  : {'yes' if VENV_PY.exists() else 'NO'}\n")
    if VENV_PY.exists():
        print(f"  Run it with the project's virtual environment instead:\n\n"
              f"      {VENV_PY} {Path(__file__).name}\n")
    raise SystemExit(2)

DEFAULT_URL = "http://localhost:8600"

# A turn is Whisper + a local 7B model + the optimizer. Seconds, not milliseconds — and the
# FIRST audio turn also pays for loading the Whisper weights off disk. A tight timeout here
# reports a failure that is really impatience, which is the most expensive kind of false
# alarm a test can raise, so these are deliberately generous.
HEALTH_TIMEOUT = 60
TURN_TIMEOUT = 240
AUDIO_TIMEOUT = 600

SLOTS = ("victims", "location", "hazards")
MAX_TURNS = 8            # three askable slots; anything past this is a loop, not a call

PASS, FAIL, SKIP = "PASS", "FAIL", "SKIP"


class ServerDown(Exception):
    """Nothing is listening. Not a test failure — a test that could not start."""


# ----------------------------------------------------------------------------------------
# The client. Exactly the four calls app.js makes, and nothing else.
# ----------------------------------------------------------------------------------------
class Console:
    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/")

    def _post(self, path: str, timeout: int, **kw) -> dict:
        try:
            r = requests.post(f"{self.base}{path}", timeout=timeout, **kw)
        except requests.exceptions.ConnectionError as exc:
            raise ServerDown(str(exc)) from exc
        r.raise_for_status()
        return r.json()

    def health(self) -> dict:
        try:
            r = requests.get(f"{self.base}/api/health", timeout=HEALTH_TIMEOUT)
        except requests.exceptions.ConnectionError as exc:
            raise ServerDown(str(exc)) from exc
        r.raise_for_status()
        return r.json()

    def session(self) -> dict:
        return self._post("/api/session", TURN_TIMEOUT)

    def text(self, session_id: str, text: str) -> dict:
        return self._post("/api/text", TURN_TIMEOUT,
                          json={"session_id": session_id, "text": text})

    def utterance(self, session_id: str, wav: bytes) -> dict:
        return self._post("/api/utterance", AUDIO_TIMEOUT,
                          data={"session_id": session_id},
                          files={"audio": ("utterance.wav", wav, "audio/wav")})


def start_hint(base: str) -> str:
    return (f"\n  Nothing is listening on {base}.\n\n"
            f"  Start the console server first — from {ROOT} :\n\n"
            f"      {VENV_PY} -m uvicorn console.server:app --port 8600\n\n"
            f"  then run this test again. (Port 8501 is the Streamlit app; leave it alone.)\n")


def wait_for_server(cx: Console, seconds: int = 0) -> bool:
    """Is anything listening? With --wait, keep asking until there is.

    Uvicorn imports Whisper and torch at start-up, which takes the better part of a minute
    on this machine — long enough that a test launched immediately after the server would
    fail on nothing but timing.

    Only a refused connection counts as "not there". A server that answers with a 500 IS
    there, and that is a real failure the checks below should report properly rather than
    have it misfiled as "you forgot to start it".
    """
    deadline = time.time() + seconds
    while True:
        try:
            cx.health()
            return True
        except ServerDown:
            if time.time() >= deadline:
                return False
            print(f"  ... waiting for {cx.base} ({int(deadline - time.time())}s left)")
            time.sleep(5)
        except requests.exceptions.RequestException:
            return True                       # it answered, just not well


# ----------------------------------------------------------------------------------------
# Rendering — the transcript a reader can check by eye against the assertions below.
# ----------------------------------------------------------------------------------------
def fmt_slots(slots: dict | None) -> str:
    out = []
    for name in SLOTS:
        s = (slots or {}).get(name) or {}
        if s.get("known"):
            out.append(f"{name}={s.get('value')!r}")
        else:
            out.append(f"{name}=MISSING" + ("(asked)" if s.get("asked") else ""))
    return "  ".join(out)


def fmt_stages(stages) -> str:
    try:
        return "  ".join(f"{s['name']} {float(s['ms']):.0f}ms" for s in (stages or []))
    except (TypeError, KeyError, ValueError):
        return ""


def show_turn(said: str, r: dict) -> None:
    print(f"    CALLER : {said}")
    if r.get("error"):
        print(f"    ERROR  : {r['error']}")
    ask = r.get("asked_slot")
    tail = f"   [asks {ask}]" if ask else ("   [done]" if r.get("done") else "")
    print(f"    AGENT  : {r.get('agent_says')}{tail}")
    print(f"             {fmt_slots(r.get('slots'))}")
    stages = fmt_stages(r.get("stages"))
    if stages:
        print(f"             {stages}")
    ho = r.get("handoff") or {}
    if ho.get("triggered"):
        print(f"             HANDOFF: {ho.get('reason')}")
    print()


# ----------------------------------------------------------------------------------------
# Driving a call. `answer_for` is the caller: it is handed the slot the agent asked about,
# which is the whole point — the test does not decide the agenda, the agent does.
# ----------------------------------------------------------------------------------------
def drive(cx: Console, sid: str, opening: str, answer_for, stop=None) -> list:
    """Returns [(what the caller said, TurnResult), ...] for the whole call."""
    turns = [(opening, cx.text(sid, opening))]
    show_turn(*turns[-1])
    while len(turns) < MAX_TURNS:
        r = turns[-1][1]
        if r.get("done") or (stop and stop(turns)):
            break
        slot = r.get("asked_slot")
        if not slot:
            break                    # not done, but asked nothing — the caller has no cue
        said = answer_for(slot)
        turns.append((said, cx.text(sid, said)))
        show_turn(*turns[-1])
    return turns


def asked_sequence(turns: list) -> list:
    return [r.get("asked_slot") for _, r in turns if r.get("asked_slot")]


def first_error(turns: list) -> str | None:
    for _, r in turns:
        if r.get("error"):
            return str(r["error"])
    return None


# ----------------------------------------------------------------------------------------
# Speech. Lifted from mtp2_eval/pipeline_test.py so the audio leg is exercised by the same
# real Windows voices the pipeline test uses — not by a synthetic tone that proves only
# that multipart upload works.
# ----------------------------------------------------------------------------------------
def say_to_wav(text: str, voice_hint: str = "David") -> bytes:
    out = Path(tempfile.gettempdir()) / f"psap_console_{abs(hash(text)) % 10**8}.wav"
    ps = (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        f"try {{ $s.SelectVoice('Microsoft {voice_hint} Desktop') }} catch {{}}; "
        f"$s.SetOutputToWaveFile('{out}'); "
        f"$s.Speak('{text.replace(chr(39), chr(39) * 2)}'); $s.Dispose()"
    )
    subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                   capture_output=True, timeout=180)
    if not out.exists() or out.stat().st_size < 2048:
        raise RuntimeError("Windows speech synthesis produced no usable WAV")
    return out.read_bytes()


# ----------------------------------------------------------------------------------------
class Report:
    def __init__(self) -> None:
        self.rows: list[tuple[str, str, str]] = []

    def add(self, status: str, name: str, detail: str = "") -> None:
        self.rows.append((status, name, detail))
        print(f"  --> [{status}] {name}" + (f"   {detail}" if detail else ""))
        print()

    def ok(self, name, detail=""):   self.add(PASS, name, detail)
    def bad(self, name, detail=""):  self.add(FAIL, name, detail)
    def skip(self, name, why):       self.add(SKIP, name, why)

    def verdict(self, name, ok: bool, detail=""):
        (self.ok if ok else self.bad)(name, detail)


# ----------------------------------------------------------------------------------------
# CHECK 1 — every dependency reports itself, and anything false says why.
# ----------------------------------------------------------------------------------------
def check_health(cx: Console, rep: Report) -> dict:
    print("=" * 88)
    print("CHECK 1 — /api/health reports each dependency, with a reason for anything false")
    print("=" * 88)
    h = cx.health()
    detail = h.get("detail") or {}
    problems = []
    if not isinstance(detail, dict):
        problems.append(f"`detail` is {type(detail).__name__}, not an object")
        detail = {}
    for flag in ("whisper", "ollama", "optimizer", "policy"):
        if flag not in h:
            problems.append(f"missing flag {flag!r}")
            continue
        val = h[flag]
        if not isinstance(val, bool):
            problems.append(f"{flag} is {val!r}, not a boolean")
            continue
        reason = str(detail.get(flag) or "").strip()
        print(f"    {flag:<10} {'yes' if val else 'NO '}"
              + (f"   — {reason}" if not val else ""))
        # A false flag with no explanation is the failure mode this check exists for: the
        # operator sees a dead console and has nothing to act on.
        if not val and not reason:
            problems.append(f"{flag} is false but detail gives no reason")
    print()
    rep.verdict("health reports the four flags, and explains any that are false",
                not problems, "; ".join(problems))
    return h


# ----------------------------------------------------------------------------------------
# CHECKS 2-5 — the full call. One incomplete opening line, answered as the agent asks.
# ----------------------------------------------------------------------------------------
OPENING = "There has been a car crash on Ring Road."

ANSWERS = {
    "victims": "Two people are hurt, one of them is bleeding badly.",
    "location": "Ring Road near Karol Bagh metro station.",
    "hazards": "Petrol is leaking from one of the cars.",
}


def check_full_call(cx: Console, rep: Report) -> None:
    print("=" * 88)
    print("CHECKS 2-5 — a full call from an INCOMPLETE report")
    print("=" * 88)
    print("  The opening line states neither an injury count nor a hazard. Everything after")
    print("  it is the agent's choice of question; the caller only answers what is asked.\n")

    s = cx.session()
    sid = s.get("session_id")
    if not sid:
        rep.bad("incomplete report — the agent asks for the missing facts",
                f"/api/session returned no session_id: {s!r}")
        return
    print(f"    AGENT  : {s.get('agent_says')}\n")

    turns = drive(cx, sid, OPENING, lambda slot: ANSWERS.get(slot, "I don't know."))
    asked = asked_sequence(turns)
    final = turns[-1][1]
    err = first_error(turns)

    # ---- CHECK 2: it ASKS, rather than assuming ----------------------------------------
    # Two separate things, and both matter. Dispatching straight off the opening line means
    # the casualty count was guessed; not asking about victims at all means the one question
    # the exercise exists to ask never got asked.
    problems = []
    if turns[0][1].get("done"):
        problems.append("turn 1 came back done=true — dispatched off a report with no "
                        "casualty count")
    if "victims" not in asked:
        problems.append("never asked about victims")
    v0 = ((turns[0][1].get("slots") or {}).get("victims") or {})
    if v0.get("known"):
        problems.append("victims read as KNOWN on turn 1, though the caller gave no count")
    if err:
        problems.append(f"a turn returned an error: {err}")
    rep.verdict("incomplete report — the agent asks for the missing facts, not assumes them",
                not problems,
                "; ".join(problems) or f"asked {asked}")

    # ---- CHECK 3: the answers actually land --------------------------------------------
    fslots = final.get("slots") or {}
    known_first = sum(bool(((turns[0][1].get("slots") or {}).get(n) or {}).get("known"))
                      for n in SLOTS)
    known_last = sum(bool((fslots.get(n) or {}).get("known")) for n in SLOTS)
    problems = []
    if not (fslots.get("victims") or {}).get("known"):
        problems.append("victims still MISSING after the caller answered the question")
    if known_last <= known_first:
        problems.append(f"no slot filled during the call ({known_first} -> {known_last})")
    rep.verdict("slots fill in as the caller answers",
                not problems,
                "; ".join(problems) or f"{known_first} known -> {known_last} known: "
                                       f"{fmt_slots(fslots)}")

    # ---- CHECK 4: the call ends, and a dispatch comes out ------------------------------
    problems = []
    if not final.get("done"):
        problems.append(f"call never finished — {len(turns)} turns, asked {asked}")
    d = final.get("dispatch")
    if final.get("done") and not isinstance(d, dict):
        problems.append(f"done=true but dispatch is {d!r}")
    elif isinstance(d, dict):
        if d.get("available"):
            a = d.get("assignment") or {}
            missing = [k for k in ("unit_id", "base", "eta_min", "hospital") if not a.get(k)]
            if missing:
                problems.append(f"dispatch available but assignment omits {missing}")
            else:
                print(f"    DISPATCH units={d.get('units')}  {a['unit_id']} from "
                      f"{a['base']}  ETA {a['eta_min']} min  -> {a['hospital']}")
                print(f"             chain closes: {a.get('chain_closes')}  "
                      f"total {a.get('total_min')} min\n")
        else:
            # The optimizer's artifacts are absent. The ONLY acceptable behaviour is to say
            # so. An invented ETA here is the single most dangerous thing this console could
            # print, because it looks exactly like a real one.
            reason = str(d.get("reason") or "").strip()
            if not reason:
                problems.append("dispatch unavailable with no reason given")
            if d.get("assignment") is not None:
                problems.append("dispatch unavailable but an assignment was returned anyway")
            blob = json.dumps(d) + " " + str(final.get("agent_says") or "")
            invented = re.search(r"\b\d+(?:\.\d+)?\s*(?:min\b|minute)", blob, re.I)
            if invented:
                problems.append(f"FABRICATED ETA in an unavailable dispatch: "
                                f"{invented.group(0)!r}")
            print(f"    DISPATCH unavailable — {reason or '(no reason)'}\n")
    rep.verdict("the call reaches done, and a dispatch is produced (or refused with a reason)",
                not problems, "; ".join(problems))

    # ---- CHECK 5: no slot asked twice ---------------------------------------------------
    # The regression this guards actually shipped: the agent asked for the address four
    # times in a row and never asked whether anyone was hurt.
    dupes = sorted({s for s in asked if asked.count(s) > 1})
    rep.verdict("no slot is asked twice across the call",
                not dupes,
                f"repeated {dupes} in {asked}" if dupes else f"asked {asked}")


# ----------------------------------------------------------------------------------------
# CHECK 6 — "a shop" is not a location.
# ----------------------------------------------------------------------------------------
# The opening names casualties so `victims` is already known, which leaves `location` as the
# first thing the agent must ask for. Then the caller gives it a non-place.
UNROUTABLE_OPENING = "There has been a crash and two people are hurt."
NON_PLACE = "a shop"


def check_unroutable_location(cx: Console, rep: Report) -> None:
    print("=" * 88)
    print("CHECK 6 — a location the geo-engine cannot route must be RE-ASKED")
    print("=" * 88)
    print("  Whisper heard 'Karol Bagh' as 'Carol Bogg' and the agent accepted it; the")
    print("  geo-engine then matched it to a zone across the city at 0.44 confidence.")
    print("  'Known' has to mean routable, so 'a shop' must not end the question.\n")

    s = cx.session()
    sid = s.get("session_id")
    if not sid:
        rep.bad("an unroutable location is re-asked, not accepted",
                f"/api/session returned no session_id: {s!r}")
        return

    # Answer everything normally EXCEPT the location, which gets the non-place. Stop as soon
    # as the non-place has been given and the agent has responded to it.
    given = {"n": 0}

    def answer(slot: str) -> str:
        if slot == "location":
            given["n"] += 1
            return NON_PLACE
        return ANSWERS.get(slot, "I don't know.")

    turns = drive(cx, sid, UNROUTABLE_OPENING, answer,
                  stop=lambda t: given["n"] >= 1 and t[-1][0] == NON_PLACE)
    asked = asked_sequence(turns)

    if "location" not in asked:
        rep.bad("an unroutable location is re-asked, not accepted",
                f"the agent never asked where the incident was, on a call that gave no "
                f"location at all (asked {asked})")
        return

    after = turns[-1][1]
    loc = (after.get("slots") or {}).get("location") or {}
    accepted = (str(loc.get("value") or "").strip().lower() == NON_PLACE
                or bool(loc.get("known")))
    re_asked = after.get("asked_slot") == "location"

    if re_asked:
        detail = f"asked {asked} — location asked again after {NON_PLACE!r}"
    elif accepted:
        # The worst outcome: an ambulance routed to "a shop".
        detail = (f"ACCEPTED {NON_PLACE!r} as the location "
                  f"(known={loc.get('known')}, value={loc.get('value')!r}) — this would "
                  f"route a vehicle to a generic noun")
    else:
        # Not accepted — but not asked again either, which leaves the location permanently
        # unknown and the call heading for dispatch without one.
        #
        # This is a seam in the design doc, not necessarily a slip. `question_planner`
        # promises each slot is asked "at most once", and `next_slot` enforces that by
        # skipping any slot already in the `asked` set — so once `location` goes into that
        # set it can never come back, whatever the caller answered. The Testing section
        # nonetheless requires an unroutable answer to be re-asked. Both cannot hold.
        # The resolution belongs in session.py: a slot is only spent once its answer was
        # USABLE, so an unroutable location leaves the question outstanding.
        detail = (f"did NOT re-ask (next asked_slot={after.get('asked_slot')!r}); location "
                  f"left known={loc.get('known')} value={loc.get('value')!r}. `next_slot` "
                  f"skips any slot in `asked`, so session.py must only mark a slot asked "
                  f"once its answer was usable — otherwise the call dispatches with no "
                  f"routable location")
    rep.verdict("an unroutable location is re-asked, not accepted", re_asked, detail)


# ----------------------------------------------------------------------------------------
# CHECK 7 — the microphone leg.
# ----------------------------------------------------------------------------------------
SPOKEN = "There has been a car crash on Ring Road."
# Content words that must survive the round trip. Not the whole sentence: this is a test of
# the console's audio path, not a word-error-rate benchmark, and Whisper is allowed to
# stumble over an article. Two of these four means the caller was genuinely heard.
SPOKEN_KEYS = ("car", "crash", "ring", "road")


def _loose(s) -> str:
    """Case- and punctuation-insensitive form, for comparing text the server may tidy."""
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", str(s or "").lower())).strip()


def check_audio(cx: Console, rep: Report, health: dict) -> None:
    print("=" * 88)
    print("CHECK 7 — real synthesised speech round-trips through /api/utterance")
    print("=" * 88)

    if health.get("whisper") is False:
        rep.skip("audio round-trips through /api/utterance",
                 "SKIPPED — /api/health reports whisper unavailable: "
                 + str((health.get("detail") or {}).get("whisper") or "no reason given"))
        return

    try:
        wav = say_to_wav(SPOKEN)
    except Exception as exc:                   # noqa: BLE001
        # No installed voice, no PowerShell, a headless box. The audio path is untested,
        # which is worth saying out loud, but it is not a fault in the console.
        rep.skip("audio round-trips through /api/utterance",
                 f"SKIPPED — Windows speech synthesis unavailable ({exc}). The microphone "
                 f"leg was NOT exercised.")
        return

    s = cx.session()
    sid = s.get("session_id")
    if not sid:
        rep.bad("audio round-trips through /api/utterance",
                f"/api/session returned no session_id: {s!r}")
        return

    print(f"    SPOKEN : {SPOKEN}   ({len(wav)} bytes of WAV)")
    r = cx.utterance(sid, wav)
    heard = str(r.get("transcript") or "")
    print(f"    WHISPER: {heard!r}")
    show_turn("(spoken above)", r)

    lower = heard.lower()
    hits = [k for k in SPOKEN_KEYS if k in lower]
    problems = []
    if r.get("error"):
        problems.append(f"turn returned an error: {r['error']}")
    if not heard.strip():
        problems.append("transcript came back empty — the audio never reached Whisper")
    elif len(hits) < 2:
        problems.append(f"transcript does not match what was spoken (matched {hits})")
    # Compared loosely on purpose. The point is that the call ACCUMULATES what the caller
    # said — a server that lower-cases or trims the running transcript is still doing that,
    # and failing it for punctuation would be a false alarm about the wrong thing.
    if heard.strip() and _loose(heard) not in _loose(r.get("full_transcript")):
        problems.append("the utterance is missing from full_transcript — the call is not "
                        "accumulating what the caller said")
    rep.verdict("audio round-trips through /api/utterance",
                not problems, "; ".join(problems) or f"matched {hits}")


# ----------------------------------------------------------------------------------------
def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--url", default=DEFAULT_URL,
                    help=f"console server base URL (default {DEFAULT_URL})")
    ap.add_argument("--wait", type=int, default=0, metavar="SECONDS",
                    help="poll for the server for up to SECONDS before starting")
    args = ap.parse_args()

    cx = Console(args.url)
    rep = Report()

    print()
    print("=" * 88)
    print(f"LIVE CALL CONSOLE — driven over HTTP at {cx.base}")
    print("=" * 88)
    print()

    if not wait_for_server(cx, args.wait):
        print(start_hint(cx.base))
        return 2

    try:
        health = check_health(cx, rep)
        check_full_call(cx, rep)
        check_unroutable_location(cx, rep)
        check_audio(cx, rep, health)
    except ServerDown:
        # Not a failure of the console — a test that never got to run. Say how to start it
        # rather than printing a connection traceback the reader has to decode.
        print(start_hint(cx.base))
        return 2
    except requests.exceptions.HTTPError as exc:
        # The server IS up and answered wrongly. That is a real failure, and the status code
        # plus body is the most useful thing we can hand over.
        body = ""
        if exc.response is not None:
            body = (exc.response.text or "")[:600]
        print(f"\n  The server answered, but with an error:\n\n    {exc}\n    {body}\n")
        return 1
    except requests.exceptions.ReadTimeout as exc:
        print(f"\n  A request timed out: {exc}\n"
              f"  A turn runs Whisper and a local model; if this is a cold start, retry.\n")
        return 1

    print("=" * 88)
    print("SUMMARY")
    print("=" * 88)
    for status, name, detail in rep.rows:
        print(f"  [{status}] {name}")
        if detail:
            print(f"         {detail}")
    n_pass = sum(s == PASS for s, _, _ in rep.rows)
    n_fail = sum(s == FAIL for s, _, _ in rep.rows)
    n_skip = sum(s == SKIP for s, _, _ in rep.rows)
    ran = n_pass + n_fail
    print(f"\n  {n_pass}/{ran} checks pass"
          + (f", {n_skip} skipped" if n_skip else ""))
    print("\n  " + ("PASS — the agent collected every required fact before dispatching."
                    if not n_fail else
                    f"FAIL — {n_fail} check(s) failed. Details above."))
    print()
    return 1 if n_fail else 0


if __name__ == "__main__":
    raise SystemExit(main())
