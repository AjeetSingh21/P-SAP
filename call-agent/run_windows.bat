@echo off
REM Start the PSAP Call Agent app on http://localhost:8501
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Virtual environment not found. Run setup_windows.bat first.
  pause
  exit /b 1
)
call .venv\Scripts\activate.bat
echo Starting PSAP Call Agent at http://localhost:8501  (press Ctrl+C to stop)
python -m streamlit run frontend\streamlit_app.py
pause
