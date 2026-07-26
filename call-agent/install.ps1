# =====================================================================
#  PSAP Call Agent - ONE-COMMAND installer for a Windows terminal.
#
#  In VS Code's terminal (or PowerShell), paste this single line and press Enter:
#
#      irm https://raw.githubusercontent.com/AjeetSingh21/PSAP/main/call-agent/install.ps1 | iex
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
    git clone --depth 1 https://github.com/AjeetSingh21/PSAP.git $target
} else {
    Write-Host "Project already downloaded at: $target" -ForegroundColor Green
}
Set-Location $target

# 3. Hand off to the full setup + launch script (installs Python, Ollama,
#    packages, model, then opens the browser and starts the server).
& .\bootstrap.ps1
