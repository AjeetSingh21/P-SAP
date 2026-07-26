"""
Launcher for the MTP-1 Resource Allocator backend (Agent_allocator.PY).
=====================================================================

Starts the EXISTING FastAPI allocator server **completely unchanged**. This is a
frontend-side convenience script only — no file under `resource-allocation/` (MTP-1) or
`call_agent_system/` (MTP-2) is modified.

What it does:
  * reads GEMINI_API_KEY from the repo's .env (searched for, see ENV_CANDIDATES),
  * changes the working directory to the allocator folder so the server's
    relative `load_dotenv()` and credential-file path resolve correctly,
  * loads Agent_allocator.PY by its exact path (its extension is upper-case
    `.PY`, which a plain `uvicorn Agent_allocator:app` import can trip over),
  * serves it with uvicorn.

Usage (from the call-agent folder):
    python frontend/run_allocator_server.py

Then the Streamlit app's "Resource Allocation" page can reach it on
http://127.0.0.1:8000 .  Stop it with Ctrl+C.
"""
from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

FRONTEND_DIR = Path(__file__).resolve().parent
CALL_AGENT_DIR = FRONTEND_DIR.parent                 # D:/PSAP/call-agent
REPO_ROOT = CALL_AGENT_DIR.parent                    # D:/PSAP
ALLOCATOR_DIR = REPO_ROOT / "resource-allocation"    # D:/PSAP/resource-allocation
ALLOCATOR_FILE = ALLOCATOR_DIR / "Agent_allocator.PY"

# The .env has lived in more than one place across checkouts, so try each in order
# rather than assuming one. First hit wins.
ENV_CANDIDATES = (REPO_ROOT / ".env", CALL_AGENT_DIR / ".env", FRONTEND_DIR / ".env")

HOST = os.environ.get("ALLOCATOR_HOST", "127.0.0.1")
PORT = int(os.environ.get("ALLOCATOR_PORT", "8000"))


def _load_key_from_repo_env() -> None:
    """Copy keys from the repo's .env into the environment (does not overwrite).

    Returns quietly if no .env is found anywhere — main() reports the missing key,
    which is the message that actually helps.
    """
    envf = next((p for p in ENV_CANDIDATES if p.exists()), None)
    if envf is None:
        return
    for line in envf.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip().strip('"').strip("'")
        if k and k not in os.environ:
            os.environ[k] = v


def _load_allocator_app():
    """Import Agent_allocator.PY by exact path and return its FastAPI `app`.

    The file has an upper-case `.PY` extension, which importlib does not treat as
    a source suffix by default, so we force a SourceFileLoader.
    """
    from importlib.machinery import SourceFileLoader

    loader = SourceFileLoader("agent_allocator", str(ALLOCATOR_FILE))
    spec = importlib.util.spec_from_loader("agent_allocator", loader)
    if spec is None:
        sys.exit(f"Could not load allocator module from {ALLOCATOR_FILE}")
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)  # runs the backend's top-level setup, unchanged
    return module.app


def main() -> None:
    if not ALLOCATOR_FILE.exists():
        sys.exit(f"Allocator backend not found: {ALLOCATOR_FILE}")

    _load_key_from_repo_env()
    if not os.environ.get("GEMINI_API_KEY"):
        print(f"WARNING: GEMINI_API_KEY is not set — the allocator will fail to "
              f"authenticate with Gemini.\n"
              f"         Put a line `GEMINI_API_KEY=your_key_here` in {REPO_ROOT / '.env'}\n"
              f"         (get a key at https://aistudio.google.com/apikey), then re-run.",
              file=sys.stderr)

    # The backend uses a *relative* credentials path and load_dotenv(), so it must
    # run with the allocator folder as CWD.
    os.chdir(ALLOCATOR_DIR)
    sys.path.insert(0, str(ALLOCATOR_DIR))

    app = _load_allocator_app()

    import uvicorn
    print(f"MTP-1 Resource Allocator running at http://{HOST}:{PORT}  (Ctrl+C to stop)")
    uvicorn.run(app, host=HOST, port=PORT, log_level="info")


if __name__ == "__main__":
    main()
