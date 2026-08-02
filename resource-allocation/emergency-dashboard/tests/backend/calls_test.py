"""Call CRUD over the dashboard's real HTTP routes. No test framework - prints a verdict.

    call-agent\\.venv\\Scripts\\python.exe resource-allocation\\emergency-dashboard\\tests\\backend\\calls_test.py

Starts its own uvicorn on a free port against a throwaway database, drives the API the way
the React frontend does, and shuts the server down again. Nothing is left running and
nothing is written into the repository.

WHAT THIS REPLACES, AND WHY IT MATTERS
--------------------------------------
`test_calls.py` sat in this directory looking like coverage and had never executed once.
It could not even be COLLECTED: it opened with `from backend.app.main import app`, and the
first thing that import does is run `main.py`, whose own imports are `from app.api...`.
`app` is only importable with `backend/` on the path, so the file died at line 2 with
ModuleNotFoundError. That is not a subtle break - it means no one had ever run it.

Underneath the import error, every assumption in it was also wrong about this API:

    it sent      injured / deaths / vehicles_involved
    the schema has  injured_count / death_count / vehicle_count
                 (pydantic ignores unknown fields, so these were dropped in silence and
                  the assertions that read them back could never have matched)

    it fetched   /calls/1
    the routes are keyed by  event_id, a uuid string  -> every get/put/delete was a 404

    it expected  201 on create, 204 on delete
    both routes return  200

    it hardcoded id 1 and its last test DELETED id 1, so even granting all of the above
    it could only have passed on a fresh process, exactly once, in file order.

ON THE STATUS CODES
-------------------
These assert what the routes DO - 200 on create, 200 on delete - not what REST convention
would prefer (201, 204). Changing the API to satisfy a test would alter a contract the
React frontend already consumes, and that is a decision about the API rather than about
its tests. The gap is real; it is recorded here instead of being quietly closed.

WHY IT STARTS ITS OWN SERVER
----------------------------
`app/api/v1/endpoints.py` keeps calls in a module-level dict with a module-level id
counter. A fresh process is therefore the cheapest possible isolation, and it is what
makes this script repeatable - the property the file it replaces never had.
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import requests

HERE = Path(__file__).resolve()
DASHBOARD = HERE.parents[2]
BACKEND = DASHBOARD / "backend"

PASS, FAIL = "PASS", "FAIL"
_results: list[tuple[str, str, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    _results.append((PASS if ok else FAIL, name, detail))
    print(f"  --> [{PASS if ok else FAIL}] {name}" + (f"   {detail}" if detail else ""))


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_server(port: int) -> subprocess.Popen:
    """uvicorn app.main:app, run from backend/ - the same way the Dockerfile and README do.

    DATABASE_URL is overridden because `main.py` creates its tables on startup against a
    path RELATIVE to the working directory; left alone, running this would drop a stray
    emergency_dashboard.db wherever it was invoked from.
    """
    env = dict(os.environ)
    env["DATABASE_URL"] = "sqlite:///" + (
        Path(tempfile.gettempdir()) / "psap_dashboard_test.db").as_posix()
    return subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port)],
        cwd=str(BACKEND), env=env,
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
    )


def wait_until_up(base: str, proc: subprocess.Popen, timeout: int = 60) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            err = (proc.stderr.read() or b"").decode("utf-8", "replace")
            raise SystemExit(f"[X] the backend exited before it served anything:\n{err}")
        try:
            if requests.get(base + "/", timeout=2).status_code == 200:
                return
        except requests.exceptions.RequestException:
            time.sleep(0.3)
    raise SystemExit(f"[X] the backend did not answer on {base} within {timeout}s")


PAYLOAD = {"location": "123 Main St", "injured_count": 2,
           "death_count": 0, "fire_involved": False, "vehicle_count": 1}


def run(base: str) -> None:
    api = base + "/api/v1"

    def create(payload=None) -> dict:
        r = requests.post(f"{api}/calls/", json=payload or PAYLOAD, timeout=10)
        r.raise_for_status()
        return r.json()

    print("\n" + "=" * 88)
    print("CREATE")
    print("=" * 88)

    r = requests.post(f"{api}/calls/", json=PAYLOAD, timeout=10)
    body = r.json() if r.ok else {}
    check("create stores and echoes every field",
          r.status_code == 200
          and body.get("location") == "123 Main St"
          and body.get("injured_count") == 2
          and body.get("death_count") == 0
          and body.get("fire_involved") is False
          and body.get("vehicle_count") == 1,
          f"HTTP {r.status_code} {body if r.status_code != 200 else ''}")
    check("the server assigns id, event_id and created_at",
          isinstance(body.get("id"), int) and bool(body.get("event_id"))
          and bool(body.get("created_at")),
          f"id={body.get('id')} event_id={str(body.get('event_id'))[:8]}…")

    sparse = create({"location": "Ring Road"})
    check("location is the only required field",
          sparse["location"] == "Ring Road" and sparse["injured_count"] is None)

    r = requests.post(f"{api}/calls/", json={"injured_count": 1}, timeout=10)
    check("a call with no location is rejected", r.status_code == 422,
          f"HTTP {r.status_code}")

    print("\n" + "=" * 88)
    print("READ")
    print("=" * 88)

    made = create()
    r = requests.get(f"{api}/calls/{made['event_id']}", timeout=10)
    check("a call can be fetched back by its event_id",
          r.status_code == 200 and r.json() == made, f"HTTP {r.status_code}")

    r = requests.get(f"{api}/calls/no-such-event-id", timeout=10)
    check("an unknown event_id is 404, not a crash",
          r.status_code == 404 and r.json().get("detail") == "Call not found",
          f"HTTP {r.status_code}")

    before = {c["event_id"] for c in requests.get(f"{api}/calls/", timeout=10).json()}
    a, b = create(), create({"location": "Karol Bagh"})
    listed = requests.get(f"{api}/calls/", timeout=10)
    now = {c["event_id"] for c in listed.json()}
    check("the list contains every call that was created",
          listed.status_code == 200 and {a["event_id"], b["event_id"]} <= now
          and before <= now,
          f"{len(now)} call(s)")

    print("\n" + "=" * 88)
    print("UPDATE")
    print("=" * 88)

    made = create()
    r = requests.put(f"{api}/calls/{made['event_id']}",
                     json={"location": "456 Elm St", "injured_count": 3}, timeout=10)
    upd = r.json() if r.ok else {}
    check("an update changes the fields it was sent",
          r.status_code == 200 and upd.get("location") == "456 Elm St"
          and upd.get("injured_count") == 3, f"HTTP {r.status_code}")
    # exclude_unset: an omitted field means "not mentioned", never "set to null". A
    # regression here silently wipes data the caller never intended to touch.
    check("fields the update did not mention survive it",
          upd.get("vehicle_count") == 1 and upd.get("death_count") == 0
          and upd.get("event_id") == made["event_id"],
          f"vehicle_count={upd.get('vehicle_count')} death_count={upd.get('death_count')}")
    check("an update stamps updated_at", bool(upd.get("updated_at")))

    fetched = requests.get(f"{api}/calls/{made['event_id']}", timeout=10).json()
    check("the update is still there when read back",
          fetched["location"] == "456 Elm St")

    r = requests.put(f"{api}/calls/no-such-event-id", json={"location": "x"}, timeout=10)
    check("updating an unknown event_id is 404", r.status_code == 404,
          f"HTTP {r.status_code}")

    print("\n" + "=" * 88)
    print("DELETE")
    print("=" * 88)

    made = create()
    r = requests.delete(f"{api}/calls/{made['event_id']}", timeout=10)
    check("delete returns the call it removed",
          r.status_code == 200 and r.json().get("event_id") == made["event_id"],
          f"HTTP {r.status_code}")
    check("the deleted call is gone afterwards",
          requests.get(f"{api}/calls/{made['event_id']}", timeout=10).status_code == 404)
    r = requests.delete(f"{api}/calls/no-such-event-id", timeout=10)
    check("deleting an unknown event_id is 404", r.status_code == 404,
          f"HTTP {r.status_code}")


def main() -> int:
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    print("=" * 88)
    print("  emergency-dashboard backend - call CRUD")
    print("=" * 88)
    print(f"  starting uvicorn app.main:app on {base} (cwd={BACKEND}) ...")

    proc = start_server(port)
    try:
        wait_until_up(base, proc)
        print("  up.")
        run(base)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()

    print("\n" + "=" * 88)
    print("SUMMARY")
    print("=" * 88)
    for verdict, name, detail in _results:
        print(f"  [{verdict}] {name}" + (f"\n         {detail}" if verdict == FAIL and detail else ""))

    failed = [r for r in _results if r[0] == FAIL]
    print(f"\n  {len(_results) - len(failed)}/{len(_results)} checks pass")
    if failed:
        print(f"\n  FAIL — {len(failed)} check(s) failed. Details above.")
        return 1
    print("\n  PASS — the CRUD surface the dashboard talks to behaves as its schema promises.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
