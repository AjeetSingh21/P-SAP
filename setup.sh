#!/usr/bin/env bash
# =====================================================================
#  PSAP - ONE-COMMAND INSTALLER (macOS / Linux)
#
#      bash setup.sh
#
#  Installs everything the whole repository needs and then starts the
#  Call Agent demo:
#
#     * a real Python 3.11 (3.10-3.12 accepted)
#     * the call-agent virtualenv + all Python dependencies
#     * Ollama + the local gemma3 model
#     * Node.js + npm packages for the React components
#     * the Python deps for coverage-optimizer, training-kit and the
#       emergency-dashboard backend
#
#  Re-running is safe: every step checks first and skips what is done.
#
#  Flags:
#     --demo-only   only the Call Agent demo (skips Node + side components)
#     --no-launch   install everything but do not start the app
# =====================================================================
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CALL_AGENT="$ROOT/call-agent"
VENV_DIR="$CALL_AGENT/.venv"
VENV_PY="$VENV_DIR/bin/python"

MIN_MINOR=10
MAX_MINOR=12

DEMO_ONLY=0
NO_LAUNCH=0
for arg in "$@"; do
  case "$arg" in
    --demo-only) DEMO_ONLY=1 ;;
    --no-launch) NO_LAUNCH=1 ;;
    *) echo "unknown flag: $arg" >&2; exit 2 ;;
  esac
done

say()  { printf '\033[36m%s\033[0m\n' "$*"; }
good() { printf '\033[32m  [ok] %s\033[0m\n' "$*"; }
warn() { printf '\033[33m  [--] %s\033[0m\n' "$*"; }
die()  { printf '\n\033[31m  [X] %s\033[0m\n\n' "$*"; exit 1; }
have() { command -v "$1" >/dev/null 2>&1; }

OS="$(uname -s)"

# ---------------------------------------------------------------------
#  Python discovery - accept only 3.$MIN_MINOR .. 3.$MAX_MINOR, because
#  torch and openai-whisper have no dependable wheels above 3.12.
# ---------------------------------------------------------------------
python_ok() {
  local exe="$1" ver minor
  [ -x "$exe" ] || return 1
  ver="$("$exe" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null)" || return 1
  case "$ver" in 3.*) ;; *) return 1 ;; esac
  minor="${ver#3.}"
  [ "$minor" -ge "$MIN_MINOR" ] 2>/dev/null || return 1
  [ "$minor" -le "$MAX_MINOR" ] 2>/dev/null || return 1
  return 0
}

find_python() {
  local c
  # prefer 3.11, then walk down from the newest supported
  for c in python3.11 python3.12 python3.10; do
    if have "$c" && python_ok "$(command -v "$c")"; then command -v "$c"; return 0; fi
  done
  for c in /opt/homebrew/bin/python3.11 /usr/local/bin/python3.11 python3 python; do
    if [ -x "$c" ] && python_ok "$c"; then echo "$c"; return 0; fi
    if have "$c" && python_ok "$(command -v "$c")"; then command -v "$c"; return 0; fi
  done
  return 1
}

# ---------------------------------------------------------------------
#  Venv health - a virtualenv copied from another machine keeps a
#  working-looking bin/python whose pyvenv.cfg points at an interpreter
#  that is not here, so every call fails. Existence alone is not enough.
# ---------------------------------------------------------------------
venv_healthy() {
  [ -x "$VENV_PY" ] || return 1
  [ -f "$VENV_DIR/pyvenv.cfg" ] || return 1
  local home
  home="$(sed -n 's/^[[:space:]]*home[[:space:]]*=[[:space:]]*//p' "$VENV_DIR/pyvenv.cfg" | head -n1)"
  [ -n "$home" ] && [ ! -d "$home" ] && return 1
  "$VENV_PY" -c 'import sys' >/dev/null 2>&1 || return 1
  return 0
}

pip_install() {
  local req="$1" label="$2"
  [ -f "$req" ] || { warn "$label - no requirements file, skipped"; return; }
  say "  installing $label ..."
  "$VENV_PY" -m pip install --disable-pip-version-check -q -r "$req" \
    || die "installing $label failed (see the pip output above)"
  good "$label"
}

echo
say "====================================================="
say "   PSAP - full install"
say "   First run takes 10-20 minutes and needs internet."
say "====================================================="
echo

[ -d "$CALL_AGENT" ] || die "run this from the repository root (call-agent/ not found next to setup.sh)"

# --- 1. Python -------------------------------------------------------
say "[1/6] Python 3.11"
PY="$(find_python || true)"
if [ -z "${PY:-}" ]; then
  if [ "$OS" = "Darwin" ]; then
    have brew || die "no usable Python 3.$MIN_MINOR-3.$MAX_MINOR and Homebrew is missing. Install Homebrew from https://brew.sh then re-run."
    warn "installing python@3.11 via Homebrew"
    brew install python@3.11 || die "brew install python@3.11 failed"
    export PATH="$(brew --prefix)/opt/python@3.11/libexec/bin:$PATH"
  elif have apt-get; then
    warn "installing python3.11 via apt (sudo required)"
    sudo apt-get update -qq && sudo apt-get install -y python3.11 python3.11-venv || die "apt install failed"
  elif have dnf; then
    warn "installing python3.11 via dnf (sudo required)"
    sudo dnf install -y python3.11 || die "dnf install failed"
  else
    die "no usable Python 3.$MIN_MINOR-3.$MAX_MINOR found and no known package manager. Install Python 3.11 and re-run."
  fi
  PY="$(find_python || true)"
  [ -n "${PY:-}" ] || die "Python 3.11 installed but not visible on PATH. Open a new terminal and re-run."
fi
good "$("$PY" -c 'import sys; print("%d.%d" % sys.version_info[:2])') at $PY"

# --- 2. call-agent virtualenv ---------------------------------------
say "[2/6] call-agent virtualenv"
if venv_healthy; then
  good "existing .venv is healthy"
else
  [ -e "$VENV_DIR" ] && { warn "existing .venv is unusable - rebuilding it"; rm -rf "$VENV_DIR"; }
  "$PY" -m venv "$VENV_DIR" || die "could not create the virtualenv at $VENV_DIR"
  good "created .venv"
fi
"$VENV_PY" -m pip install --disable-pip-version-check -q --upgrade pip setuptools wheel
# requirements-windows.txt is the full dependency set and is cross-platform
# despite the name; requirements.txt is the cut-down frontend-only list.
pip_install "$CALL_AGENT/requirements-windows.txt" "call-agent dependencies"

# Whisper can install cleanly and still fail to load (numba needs a working
# llvmlite for the platform). pip reports success either way, so check the
# import rather than trusting the install.
if "$VENV_PY" -c 'import whisper' >/dev/null 2>&1; then
  good "voice input available (openai-whisper)"
elif "$VENV_PY" -c 'from faster_whisper import WhisperModel' >/dev/null 2>&1; then
  good "voice input available (faster-whisper - openai-whisper will not load here)"
else
  warn "voice input unavailable - neither speech backend will load."
  warn "  Sample calls and typed calls are unaffected; only the microphone is."
  warn "  openai-whisper: $("$VENV_PY" -c 'import whisper' 2>&1 | tail -n1)"
  warn "  faster-whisper: $("$VENV_PY" -c 'from faster_whisper import WhisperModel' 2>&1 | tail -n1)"
fi

# Git LFS: adapter_model.safetensors (78 MB) lives in LFS. A clone without
# git-lfs yields a ~130-byte pointer instead of weights, and the fine-tuned
# dispatcher then fails on an unreadable file.
ADAPTER="$CALL_AGENT/mtp1_eval/retune/gemma_adapter/adapter_model.safetensors"
if [ -f "$ADAPTER" ] && [ "$(wc -c < "$ADAPTER")" -lt 10000 ]; then
  warn "adapter_model.safetensors is an LFS pointer, not the real weights."
  if have git; then
    warn "  fetching it with git lfs ..."
    ( cd "$ROOT" && git lfs install >/dev/null 2>&1 && git lfs pull >/dev/null 2>&1 ) || true
    if [ "$(wc -c < "$ADAPTER")" -gt 10000 ]; then good "LFS weights fetched"
    else warn "  still a pointer - install Git LFS from https://git-lfs.com then run: git lfs pull"; fi
  else
    warn "  install Git LFS from https://git-lfs.com, then run: git lfs pull"
  fi
fi

# --- 3. Ollama + local model ----------------------------------------
say "[3/6] Ollama + gemma3 model"
if ! have ollama; then
  if [ "$OS" = "Darwin" ]; then
    have brew || die "Ollama is missing and Homebrew is unavailable. Install Ollama from https://ollama.com/download then re-run."
    warn "installing Ollama via Homebrew"
    brew install ollama || die "brew install ollama failed"
  else
    warn "installing Ollama using the official installer from https://ollama.com/install.sh"
    curl -fsSL https://ollama.com/install.sh | sh || die "Ollama install failed - see https://ollama.com/download"
  fi
fi
have ollama || die "Ollama installed but not on PATH. Open a new terminal and re-run."

if ! ollama list >/dev/null 2>&1; then
  warn "starting the Ollama background server"
  (ollama serve >/dev/null 2>&1 &)
  sleep 6
fi

if ollama list 2>/dev/null | grep -q 'gemma3:4b'; then
  good "gemma3:4b already downloaded"
else
  warn "downloading gemma3:4b (~3.3 GB, one time)"
  ollama pull gemma3:4b || die "downloading the model failed - check your internet connection and re-run."
fi
ollama list 2>/dev/null | grep -q 'gemma3:7b' || ollama cp gemma3:4b gemma3:7b >/dev/null 2>&1
good "local model ready"

# --- 4. the other Python components ---------------------------------
if [ "$DEMO_ONLY" -eq 1 ]; then
  say "[4/6] side components - skipped (--demo-only)"
else
  say "[4/6] coverage-optimizer / training-kit / dashboard backend"
  pip_install "$ROOT/coverage-optimizer/requirements.txt" "coverage-optimizer"
  pip_install "$ROOT/training-kit/requirements.txt"       "training-kit"
  pip_install "$ROOT/resource-allocation/emergency-dashboard/backend/requirements.txt" "dashboard backend"
fi

# --- 5. Node components ---------------------------------------------
if [ "$DEMO_ONLY" -eq 1 ]; then
  say "[5/6] Node components - skipped (--demo-only)"
else
  say "[5/6] Node.js + React components"
  if ! have npm; then
    if [ "$OS" = "Darwin" ] && have brew; then
      warn "installing Node.js via Homebrew"; brew install node || warn "brew install node failed"
    elif have apt-get; then
      warn "installing Node.js via apt (sudo required)"; sudo apt-get install -y nodejs npm || warn "apt install node failed"
    else
      warn "npm not found - skipping the React components"
    fi
  fi
  if have npm; then
    for proj in "simulation/emergency-sim-full" "resource-allocation/emergency-dashboard/frontend"; do
      [ -f "$ROOT/$proj/package.json" ] || continue
      say "  npm install in $proj ..."
      # emergency-dashboard/frontend pins react-scripts 5.0.1, whose peerOptional
      # typescript is "^3.2.1 || ^4" while the project asks for ^5.9. npm 7+ calls
      # that fatal; the pair actually works, so fall back the way npm suggests.
      if ( cd "$ROOT/$proj" && npm install --no-fund --no-audit --loglevel=error ); then
        good "$proj"
      elif ( cd "$ROOT/$proj" && npm install --no-fund --no-audit --loglevel=error --legacy-peer-deps ); then
        good "$proj (needed --legacy-peer-deps)"
      else
        warn "npm install failed in $proj - the demo does not need it"
      fi
    done
  else
    warn "Node.js unavailable - React components skipped (the main demo is unaffected)"
  fi
fi

# --- 6. launch -------------------------------------------------------
echo
printf '\033[32m=====================================================\033[0m\n'
printf '\033[32m   INSTALL COMPLETE\033[0m\n'
printf '\033[32m=====================================================\033[0m\n'
echo
echo "  Run the demo again later with:"
echo "      bash setup.sh"
echo "  Project Python (use this, not plain 'python'):"
echo "      call-agent/.venv/bin/python"
echo

if [ "$NO_LAUNCH" -eq 1 ]; then say "--no-launch given, not starting the app."; exit 0; fi

say "[6/6] starting the app - a browser tab opens in a few seconds"
( sleep 12
  if [ "$OS" = "Darwin" ]; then open http://localhost:8501 >/dev/null 2>&1
  else xdg-open http://localhost:8501 >/dev/null 2>&1 || true; fi ) &
cd "$CALL_AGENT"
exec "$VENV_PY" -m streamlit run frontend/streamlit_app.py
