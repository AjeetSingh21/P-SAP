@echo off
REM The installer now lives at the repository root and covers the whole project.
REM This file is kept so the old double-click path still works.
title PSAP - install and run
cd /d "%~dp0.."
if not exist "setup.ps1" (
  echo.
  echo  [X] setup.ps1 was not found next to this folder.
  echo      Make sure you extracted the WHOLE project, not just call-agent\.
  echo.
  pause
  exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -File "setup.ps1" %*
echo.
echo  The app has stopped. You can close this window now.
pause
