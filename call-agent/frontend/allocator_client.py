"""
HTTP client for the MTP-1 Resource Allocator backend (Agent_allocator.PY).
=========================================================================

The Streamlit frontend uses this to hand a call transcript to the Resource
Allocation Agent and read back its dispatch recommendation. The allocator is
called over HTTP exactly as it was written — nothing in `resource-allocation/` or
`call_agent_system/` is imported or modified here. Uses only the standard
library, so it adds no new dependency to the deployed frontend.

Allocator contract (from Agent_allocator.PY):
    POST /process   body: {"transcript": "<conversation text>"}
    ->  {"result": {"location", "incident_type", "ambulance", "pcr",
                    "fire_engine"}, "logs": [...]}
    GET  /logs      ->  [ ...previous results... ]   (used as a health check)
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request

DEFAULT_URL = "http://127.0.0.1:8000"

# The exact fields the MTP-1 allocator returns, in display order.
RESULT_FIELDS = ("location", "incident_type", "ambulance", "pcr", "fire_engine")


class AllocatorError(RuntimeError):
    """Raised when the allocator is unreachable or returns an error."""


def server_up(base_url: str = DEFAULT_URL, timeout: float = 1.5) -> bool:
    """True if the allocator server answers on /logs."""
    try:
        with urllib.request.urlopen(f"{base_url}/logs", timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


def allocate(transcript: str, base_url: str = DEFAULT_URL, timeout: float = 90.0) -> dict:
    """Send a transcript to /process and return the allocator's result dict.

    Raises AllocatorError if the server is unreachable or reports an error.
    """
    payload = json.dumps({"transcript": transcript or ""}).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url}/process",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.URLError as exc:
        raise AllocatorError(
            f"Could not reach the allocator at {base_url}. Start it with:  "
            f"python frontend/run_allocator_server.py  ({exc})"
        ) from exc
    except Exception as exc:  # noqa: BLE001 - surface anything else cleanly
        raise AllocatorError(f"Allocator request failed: {exc}") from exc

    if body.get("result") is None:
        err = body.get("error") or {}
        raise AllocatorError(err.get("message", "Allocator returned no result."))
    return body["result"]
