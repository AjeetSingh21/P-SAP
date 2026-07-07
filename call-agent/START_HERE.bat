@echo off
title PSAP Call Agent - setup and run
cd /d "%~dp0"
echo.
echo  ============================================================
echo    PSAP Call Agent
echo.
echo    Double-clicked me? Great - just wait.
echo    The FIRST time, this installs Python, Ollama and the model.
echo    It can take 10-20 minutes and needs an internet connection.
echo.
echo    A browser tab will open by itself when it is ready.
echo    Please keep THIS black window open the whole time.
echo  ============================================================
echo.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0bootstrap.ps1"
echo.
echo  The app has stopped. You can close this window now.
pause
