@echo off
REM ============================================================
REM  PSAP Call Agent - one-shot Windows 11 setup
REM  Run this ONCE from the project folder (double-click or:
REM     setup_windows.bat
REM ============================================================
setlocal enabledelayedexpansion
cd /d "%~dp0"
echo.
echo ==========================================================
echo   PSAP Call Agent - Windows setup
echo ==========================================================

REM --- 1. Python present? ---
where python >nul 2>nul
if errorlevel 1 (
  echo [X] Python not found.
  echo     Install Python 3.11 from https://www.python.org/downloads/
  echo     IMPORTANT: tick "Add python.exe to PATH" during install, then re-run this.
  pause
  exit /b 1
)
echo [OK] Python found:
python --version

REM --- 2. Virtual environment ---
if not exist ".venv\Scripts\python.exe" (
  echo [..] Creating virtual environment (.venv) ...
  python -m venv .venv
)
call .venv\Scripts\activate.bat

REM --- 3. Python packages ---
echo [..] Installing Python packages (this can take several minutes) ...
python -m pip install --upgrade pip
pip install -r requirements-windows.txt
if errorlevel 1 (
  echo [X] Package install failed. See the error above.
  pause
  exit /b 1
)
echo [OK] Python packages installed.

REM --- 4. Ollama + the local Gemma-3 model ---
where ollama >nul 2>nul
if errorlevel 1 (
  echo.
  echo [X] Ollama not found.
  echo     Install it from https://ollama.com/download/windows ,
  echo     then re-run this script to pull the local model.
  pause
  exit /b 1
)
echo [..] Pulling the local model gemma3:4b (~3.3 GB, one time) ...
ollama pull gemma3:4b
echo [..] Aliasing it to the tag the app expects (gemma3:7b) ...
ollama cp gemma3:4b gemma3:7b

echo.
echo ==========================================================
echo   SETUP COMPLETE.
echo   Start the app with:   run_windows.bat
echo   Then open:            http://localhost:8501
echo.
echo   (Optional) To enable the fine-tuned dispatcher button,
echo   see the "Optional" section in WINDOWS_SETUP.md.
echo ==========================================================
pause
endlocal
