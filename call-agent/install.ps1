# =====================================================================
#  PSAP Call Agent - ONE-COMMAND installer for a Windows terminal.
#
#  In VS Code's terminal (or PowerShell), paste this single line and press Enter:
#
#      irm https://raw.githubusercontent.com/AjeetSingh21/P-SAP/main/call-agent/install.ps1 | iex
#
#  It installs Git (if needed), downloads the project, then installs
#  Python, Ollama, all packages and the local model, and starts the app.
#  Re-running is safe - it skips whatever is already there.
# =====================================================================
$ErrorActionPreference = "Stop"
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass -Force -ErrorAction SilentlyContinue

function Refresh-Path {
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" +
                [Environment]::GetEnvironmentVariable("Path", "User")
}
function Have($c) { [bool](Get-Command $c -ErrorAction SilentlyContinue) }

Write-Host ""
Write-Host "==============================================================" -ForegroundColor Cyan
Write-Host "   PSAP Call Agent - one-command installer" -ForegroundColor Cyan
Write-Host "   This downloads and installs everything (10-20 min)."        -ForegroundColor Cyan
Write-Host "==============================================================" -ForegroundColor Cyan
Write-Host ""

# winget (App Installer) is built into Windows 11
if (-not (Have winget)) {
    Write-Host "[X] 'winget' is missing. Open the Microsoft Store, install 'App Installer'," -ForegroundColor Red
    Write-Host "    then run this command again." -ForegroundColor Red
    return
}

# 1. Git (needed to download the project)
if (-not (Have git)) {
    Write-Host "Installing Git ..." -ForegroundColor Yellow
    winget install -e --id Git.Git --silent --accept-source-agreements --accept-package-agreements
    Refresh-Path
}

# 2. Download the project into a 'PSAP' folder in the current directory
$target = Join-Path (Get-Location) "PSAP"
if (-not (Test-Path (Join-Path $target ".git"))) {
    Write-Host "Downloading the project into: $target" -ForegroundColor Yellow
    # LFS BEFORE the clone, not after. adapter_model.safetensors (78 MB) is stored in
    # LFS, and a clone on a machine where LFS was never enabled silently fetches a
    # ~130-byte text pointer instead of the weights. setup.ps1 does detect that and
    # repair it afterwards, but repairing something that need never have broken is the
    # long way round, and the failure it produces in between is unreadable.
    git lfs install 2>&1 | Out-Null
    git clone --depth 1 https://github.com/AjeetSingh21/P-SAP.git $target
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[X] Could not download the project." -ForegroundColor Red
        Write-Host "    This repository is PRIVATE. A clone only works from an account" -ForegroundColor Red
        Write-Host "    that has been given access - to anyone else GitHub answers 404." -ForegroundColor Red
        Write-Host "    Ask for access, or get a ZIP of the folder instead." -ForegroundColor Red
        return
    }
} else {
    Write-Host "Project already downloaded at: $target" -ForegroundColor Green
}
Set-Location $target

# 3. Hand off to the full setup + launch script (installs Python, Ollama,
#    packages, model, then opens the browser and starts the server).
#
# `.\setup.ps1`, NOT `.\bootstrap.ps1`. We have just changed directory to the repository
# ROOT, and bootstrap.ps1 lives in call-agent\ - so this line died on "The term
# '.\bootstrap.ps1' is not recognized" after doing everything else correctly: Git
# installed, repository cloned, and then nothing. It has been invisible only because the
# raw URL 404s while the repo is private; it would have broken for the first person to
# use this the day it was published. setup.ps1 is also the better target - it installs
# the whole repository rather than the call-agent demo alone.
& .\setup.ps1
