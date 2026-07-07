#!/usr/bin/env bash
# One-command launcher for the PSAP Call Agent frontend.
# On first run it creates a virtualenv and installs the (3) frontend deps,
# then starts the app at http://localhost:8501.  The backend is pure stdlib,
# so nothing else is needed for the core demo.
set -e
cd "$(dirname "$0")"

if [ ! -d ".venv" ]; then
  echo "▶ Creating virtual environment (.venv) …"
  python3 -m venv .venv
fi

echo "▶ Installing/updating frontend dependencies …"
.venv/bin/python -m pip install --quiet --upgrade pip
.venv/bin/python -m pip install --quiet "streamlit>=1.49" "pandas>=2.0" altair \
    google-generativeai   # google-generativeai enables Live mode (real Gemini API)

echo "▶ Launching PSAP Call Agent → http://localhost:8501  (Ctrl+C to stop)"
exec .venv/bin/python -m streamlit run frontend/streamlit_app.py \
     --server.port 8501 --browser.gatherUsageStats false "$@"
