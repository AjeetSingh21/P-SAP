@echo off
title PSAP - install and run
cd /d "%~dp0"
echo.
echo  ============================================================
echo    PSAP
echo.
echo    Double-clicked me? Great - just wait.
echo    The FIRST time, this installs Python, Ollama, the model,
echo    Node and every dependency. It can take 10-20 minutes and
echo    needs an internet connection.
echo.
echo    A browser tab will open by itself when it is ready.
echo    Please keep THIS black window open the whole time.
echo  ============================================================
echo.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup.ps1" %*
echo.
echo  The app has stopped. You can close this window now.
pause
