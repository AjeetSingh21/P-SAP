#requires -Version 5.1
<#
=======================================================================
  PSAP - ONE-COMMAND INSTALLER (Windows 10/11)

      powershell -ExecutionPolicy Bypass -File setup.ps1

  Installs everything the whole repository needs and then starts the
  Call Agent demo:

     * a real Python 3.11 (not the Microsoft Store stub)
     * the call-agent virtualenv + all Python dependencies
     * Ollama + the local gemma3 model
     * Node.js + npm packages for the React components
     * the Python deps for coverage-optimizer, training-kit and the
       emergency-dashboard backend

  Re-running is safe: every step checks first and skips what is done.

  Flags:
     -DemoOnly   only the Call Agent demo (skips Node + side components)
     -NoLaunch   install everything but do not start the app
=======================================================================
#>
[CmdletBinding()]
param(
    [switch]$DemoOnly,
    [switch]$NoLaunch
)

$ErrorActionPreference = 'Stop'
$Root      = $PSScriptRoot
$CallAgent = Join-Path $Root 'call-agent'
$VenvPy    = Join-Path $CallAgent '.venv\Scripts\python.exe'

# Python versions we accept. torch / openai-whisper have no reliable
# Windows wheels above 3.12, and the Store's 3.14 alias is what breaks
# a naive "is python installed?" check.
$MinMinor = 10
$MaxMinor = 12

function Say  ($m) { Write-Host $m -ForegroundColor Cyan }
function Good ($m) { Write-Host "  [ok] $m" -ForegroundColor Green }
function Warn ($m) { Write-Host "  [--] $m" -ForegroundColor Yellow }
function Die  ($m) {
    Write-Host ""
    Write-Host "  [X] $m" -ForegroundColor Red
    Write-Host ""
    Read-Host "Press Enter to close"
    exit 1
}

function Refresh-Path {
    $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' +
                [Environment]::GetEnvironmentVariable('Path', 'User')
}

function Have ($cmd) { [bool](Get-Command $cmd -ErrorAction SilentlyContinue) }

# ---------------------------------------------------------------------
#  Python discovery
#
#  C:\Users\<you>\AppData\Local\Microsoft\WindowsApps\python.exe is a
#  0-byte "app execution alias". It answers `python --version` but cannot
#  build a usable venv for this project, and its presence makes a plain
#  Get-Command check report success. Every candidate is therefore checked
#  for real size AND a version we support.
# ---------------------------------------------------------------------
function Test-PythonExe ($exe) {
    if (-not $exe)                { return $null }
    if (-not (Test-Path $exe))    { return $null }
    if ($exe -like '*\WindowsApps\*') { return $null }
    try { if ((Get-Item $exe).Length -eq 0) { return $null } } catch { return $null }

    try   { $out = & $exe -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null }
    catch { return $null }
    if ($LASTEXITCODE -ne 0 -or -not $out) { return $null }

    $parts = "$out".Trim().Split('.')
    if ($parts.Count -lt 2) { return $null }
    $minor = 0
    if (-not [int]::TryParse($parts[1], [ref]$minor)) { return $null }
    if ($parts[0] -ne '3' -or $minor -lt $MinMinor -or $minor -gt $MaxMinor) { return $null }

    return [pscustomobject]@{ Exe = $exe; Version = "3.$minor"; Minor = $minor }
}

function Find-Python {
    $candidates = New-Object System.Collections.Generic.List[string]

    # 1. the py launcher's own inventory (most reliable when present)
    $pyExe = Join-Path $env:SystemRoot 'py.exe'
    if (Test-Path $pyExe) {
        try {
            foreach ($line in (& $pyExe -0p 2>$null)) {
                if ("$line" -match '([A-Za-z]:\\[^\r\n]*python\.exe)') { $candidates.Add($Matches[1]) }
            }
        } catch { }
    }

    # 2. standard per-user and machine-wide install locations
    foreach ($minor in $MaxMinor..$MinMinor) {
        $candidates.Add((Join-Path $env:LOCALAPPDATA "Programs\Python\Python3$minor\python.exe"))
        $candidates.Add("$env:ProgramFiles\Python3$minor\python.exe")
        $candidates.Add("${env:ProgramFiles(x86)}\Python3$minor\python.exe")
    }

    # 3. whatever is on PATH (Test-PythonExe drops the Store aliases)
    foreach ($c in @('python', 'python3')) {
        try { foreach ($g in (Get-Command $c -All -ErrorAction SilentlyContinue)) { $candidates.Add($g.Source) } } catch { }
    }

    # prefer 3.11, then the newest supported
    $found = @()
    foreach ($c in $candidates) {
        $ok = Test-PythonExe $c
        if ($ok) { $found += $ok }
    }
    if (-not $found) { return $null }
    return ($found | Sort-Object @{ E = { if ($_.Minor -eq 11) { 0 } else { 1 } } }, @{ E = { -$_.Minor } } | Select-Object -First 1)
}

# ---------------------------------------------------------------------
#  Venv health
#
#  A virtualenv copied from another machine still contains a working-looking
#  Scripts\python.exe, but its pyvenv.cfg points at an interpreter that does
#  not exist here, so every call dies with "No Python at '<path>'". Checking
#  only that the file exists is what lets that failure through.
# ---------------------------------------------------------------------
function Test-VenvHealthy ($venvDir) {
    $py  = Join-Path $venvDir 'Scripts\python.exe'
    $cfg = Join-Path $venvDir 'pyvenv.cfg'
    if (-not (Test-Path $py))  { return $false }
    if (-not (Test-Path $cfg)) { return $false }

    foreach ($line in (Get-Content $cfg)) {
        if ("$line" -match '^\s*home\s*=\s*(.+?)\s*$') {
            if (-not (Test-Path $Matches[1])) { return $false }   # base interpreter gone
        }
    }
    try   { & $py -c "import sys" 2>$null | Out-Null }
    catch { return $false }
    return ($LASTEXITCODE -eq 0)
}

function New-Venv ($venvDir, $basePython) {
    if (Test-Path $venvDir) {
        Warn "existing .venv is unusable - rebuilding it"
        Remove-Item -Recurse -Force $venvDir
    }
    & $basePython -m venv $venvDir
    if ($LASTEXITCODE -ne 0) { Die "could not create the virtualenv at $venvDir" }
}

function Pip-Install ($py, $reqFile, $label) {
    if (-not (Test-Path $reqFile)) { Warn "$label - no requirements file, skipped"; return }
    Say "  installing $label ..."
    & $py -m pip install --disable-pip-version-check -q -r $reqFile
    if ($LASTEXITCODE -ne 0) { Die "installing $label failed (see the pip output above)" }
    Good $label
}

# =====================================================================
Write-Host ""
Write-Host "=====================================================" -ForegroundColor Cyan
Write-Host "   PSAP - full install" -ForegroundColor Cyan
Write-Host "   First run takes 10-20 minutes and needs internet." -ForegroundColor Cyan
Write-Host "=====================================================" -ForegroundColor Cyan
Write-Host ""

if (-not (Test-Path $CallAgent)) { Die "run this from the repository root (call-agent\ not found next to setup.ps1)" }

# --- 1. Python -------------------------------------------------------
Say "[1/6] Python 3.11"
$py = Find-Python
if (-not $py) {
    if (-not (Have winget)) {
        Die "no usable Python found and 'winget' is missing. Install Python 3.11 from https://www.python.org/downloads/release/python-3119/ (tick 'Add python.exe to PATH'), then re-run this script."
    }
    Warn "no usable Python 3.$MinMinor-3.$MaxMinor found - installing 3.11"
    winget install -e --id Python.Python.3.11 --scope user --silent `
        --accept-source-agreements --accept-package-agreements
    Refresh-Path
    $py = Find-Python
    if (-not $py) { Die "Python 3.11 was installed but is not visible yet. Close this window and run the command once more." }
}
Good "$($py.Version) at $($py.Exe)"

# --- 2. call-agent virtualenv ---------------------------------------
Say "[2/6] call-agent virtualenv"
$venvDir = Join-Path $CallAgent '.venv'
if (Test-VenvHealthy $venvDir) {
    Good "existing .venv is healthy"
} else {
    New-Venv $venvDir $py.Exe
    Good "created .venv on Python $($py.Version)"
}
& $VenvPy -m pip install --disable-pip-version-check -q --upgrade pip setuptools wheel
Pip-Install $VenvPy (Join-Path $CallAgent 'requirements-windows.txt') 'call-agent dependencies'

# Whisper installs cleanly but can still fail to LOAD: it imports numba, whose
# _dispatcher .pyd is unsigned, and Windows Smart App Control blocks unsigned
# binaries. pip reports success, so this only shows up later as the app's
# "Voice input needs Whisper - pip install openai-whisper" hint, which is wrong
# and sends people round in circles reinstalling something already installed.
$owErr = (& $VenvPy -c "import whisper"                            2>&1 | Out-String)
$owOk  = ($LASTEXITCODE -eq 0)
$fwErr = (& $VenvPy -c "from faster_whisper import WhisperModel"  2>&1 | Out-String)
$fwOk  = ($LASTEXITCODE -eq 0)

if     ($owOk) { Good "voice input available (openai-whisper)" }
elseif ($fwOk) { Good "voice input available (faster-whisper - openai-whisper is blocked here)" }
else {
    Warn "voice input unavailable - neither speech backend will load."
    Warn "  Sample calls and typed calls are unaffected; only the microphone is."
    if (($owErr + $fwErr) -match 'Application Control policy') {
        Warn "  Cause: Windows Smart App Control is blocking unsigned binaries."
        Warn "  It is in Windows Security > App & browser control. Turning it off is"
        Warn "  PERMANENT - Windows cannot re-enable it without a system reset."
    } else {
        Warn "  openai-whisper: $((($owErr -split "`n") | Where-Object { $_.Trim() } | Select-Object -Last 1).Trim())"
        Warn "  faster-whisper: $((($fwErr -split "`n") | Where-Object { $_.Trim() } | Select-Object -Last 1).Trim())"
    }
}

# Git LFS: adapter_model.safetensors (78 MB) is stored in LFS. Cloning without
# git-lfs installed silently yields a ~130-byte text pointer instead of weights,
# and the fine-tuned dispatcher then fails with an unreadable-file error.
$adapter = Join-Path $CallAgent 'mtp1_eval\retune\gemma_adapter\adapter_model.safetensors'
if ((Test-Path $adapter) -and ((Get-Item $adapter).Length -lt 10000)) {
    Warn "adapter_model.safetensors is an LFS pointer, not the real weights."
    if (Have git) {
        Warn "  fetching it with git lfs ..."
        Push-Location $Root
        try { & git lfs install 2>$null | Out-Null; & git lfs pull 2>$null | Out-Null } finally { Pop-Location }
        if ((Get-Item $adapter).Length -gt 10000) { Good "LFS weights fetched" }
        else { Warn "  still a pointer - install Git LFS from https://git-lfs.com then run: git lfs pull" }
    } else {
        Warn "  install Git LFS from https://git-lfs.com, then run: git lfs pull"
    }
}

# --- 3. Ollama + local model ----------------------------------------
Say "[3/6] Ollama + gemma3 model"
if (-not (Have ollama)) {
    Refresh-Path                                   # it may already be installed, just not on this session's PATH
    if (-not (Have ollama)) {
        if (-not (Have winget)) { Die "Ollama is missing and 'winget' is unavailable. Install it from https://ollama.com/download/windows and re-run." }
        Warn "installing Ollama"
        winget install -e --id Ollama.Ollama --silent --accept-source-agreements --accept-package-agreements
        Refresh-Path
        Start-Sleep -Seconds 5
    }
}
if (-not (Have ollama)) { Die "Ollama installed but is not on PATH yet. Close this window and run the command once more." }

$ollamaUp = $false
try { & ollama list *> $null; if ($LASTEXITCODE -eq 0) { $ollamaUp = $true } } catch { }
if (-not $ollamaUp) {
    Warn "starting the Ollama background server"
    Start-Process -FilePath 'ollama' -ArgumentList 'serve' -WindowStyle Hidden
    Start-Sleep -Seconds 6
}

$models = ''
try { $models = (& ollama list 2>$null) -join "`n" } catch { }
if ($models -match 'gemma3:4b') {
    Good "gemma3:4b already downloaded"
} else {
    Warn "downloading gemma3:4b (~3.3 GB, one time)"
    & ollama pull gemma3:4b
    if ($LASTEXITCODE -ne 0) { Die "downloading the model failed - check your internet connection and re-run." }
}
if ($models -notmatch 'gemma3:7b') { & ollama cp gemma3:4b gemma3:7b 2>$null | Out-Null }
Good "local model ready"

# --- 4. the other Python components ---------------------------------
if ($DemoOnly) {
    Say "[4/6] side components - skipped (-DemoOnly)"
} else {
    Say "[4/6] coverage-optimizer / training-kit / dashboard backend"
    Pip-Install $VenvPy (Join-Path $Root 'coverage-optimizer\requirements.txt') 'coverage-optimizer'
    Pip-Install $VenvPy (Join-Path $Root 'training-kit\requirements.txt')       'training-kit'
    Pip-Install $VenvPy (Join-Path $Root 'resource-allocation\emergency-dashboard\backend\requirements.txt') 'dashboard backend'
}

# --- 5. Node components ---------------------------------------------
if ($DemoOnly) {
    Say "[5/6] Node components - skipped (-DemoOnly)"
} else {
    Say "[5/6] Node.js + React components"
    if (-not (Have npm)) {
        Refresh-Path
        if (-not (Have npm)) {
            if (Have winget) {
                Warn "installing Node.js LTS"
                winget install -e --id OpenJS.NodeJS.LTS --silent --accept-source-agreements --accept-package-agreements
                Refresh-Path
            } else {
                Warn "npm not found and winget unavailable - skipping the React components"
            }
        }
    }
    if (Have npm) {
        foreach ($proj in @('simulation\emergency-sim-full',
                            'resource-allocation\emergency-dashboard\frontend')) {
            $dir = Join-Path $Root $proj
            if (-not (Test-Path (Join-Path $dir 'package.json'))) { continue }
            Say "  npm install in $proj ..."
            Push-Location $dir
            try {
                & npm install --no-fund --no-audit --loglevel=error
                if ($LASTEXITCODE -ne 0) { Warn "npm install failed in $proj - the demo does not need it" }
                else { Good $proj }
            } finally { Pop-Location }
        }
    } else {
        Warn "Node.js unavailable - React components skipped (the main demo is unaffected)"
    }
}

# --- 6. launch -------------------------------------------------------
Write-Host ""
Write-Host "=====================================================" -ForegroundColor Green
Write-Host "   INSTALL COMPLETE" -ForegroundColor Green
Write-Host "=====================================================" -ForegroundColor Green
Write-Host ""
Write-Host "  Run the demo again later with:" -ForegroundColor Gray
Write-Host "      powershell -ExecutionPolicy Bypass -File setup.ps1" -ForegroundColor Gray
Write-Host "  Project Python (use this, not plain 'python'):" -ForegroundColor Gray
Write-Host "      call-agent\.venv\Scripts\python.exe" -ForegroundColor Gray
Write-Host ""

if ($NoLaunch) { Say "-NoLaunch given, not starting the app."; exit 0 }

Say "[6/6] starting the app - a browser tab opens in a few seconds"
Start-Job { Start-Sleep -Seconds 12; Start-Process 'http://localhost:8501' } | Out-Null
Push-Location $CallAgent
try { & $VenvPy -m streamlit run frontend\streamlit_app.py }
finally { Pop-Location }
