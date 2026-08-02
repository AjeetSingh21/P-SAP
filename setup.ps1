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

function Quote-NativeArg ($a) {
    # Start-Process and ProcessStartInfo.Arguments take ONE string, so each
    # argument has to be quoted by hand using the rules the C runtime parses
    # back out: double any run of backslashes that precedes a quote (or the
    # closing quote), and escape embedded quotes. Call sites pass things like
    # 'from faster_whisper import WhisperModel', so this is not optional.
    $s = [string]$a
    if ($s -eq '') { return '""' }
    if ($s -notmatch '[\s"]') { return $s }
    $s = $s -replace '(\\+)(?="|$)', '$1$1'
    $s = $s -replace '"', '\"'
    return '"' + $s + '"'
}

function Invoke-Native {
    <#
      Run a native exe and hand back its exit code and output, WITHOUT letting
      PowerShell 5.1 turn stderr into a terminating error.

      In 5.1, redirecting a native command's stderr inside PowerShell wraps every
      line in a NativeCommandError ErrorRecord. With $ErrorActionPreference =
      'Stop' that aborts the entire script even when the exe exited 0. Half the
      checks in this installer are "does this import work?", which writes a
      traceback to stderr on purpose, so this has to be neutralised or the
      installer dies mid-run with a traceback and no explanation.

      It must also never wait for the child's pipes to reach end-of-file.
      `ollama list` starts the Ollama background server whenever one is not
      already up, and that server inherits the stdout pipe and holds it open for
      as long as it lives - which is forever. The old body ended in `| Out-String`,
      which waits for the PIPE to close rather than for the child to exit, so
      step 3 froze indefinitely: no output, no CPU, and no child process left to
      point at, because `ollama list` itself had exited seconds in. Worse, it was
      self-perpetuating - the next call started a fresh server and hung again.

      So: wait on the PROCESS with a timeout and keep whatever the async readers
      collected by then. Do NOT call the parameterless WaitForExit() afterwards;
      that one drains the readers to EOF and reintroduces exactly this hang.
    #>
    param(
        [Parameter(Mandatory)][string]$Exe,
        [string[]]$Arguments = @(),
        [int]$TimeoutSec = 900
    )

    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName               = $Exe
    $psi.Arguments              = (($Arguments | ForEach-Object { Quote-NativeArg $_ }) -join ' ')
    $psi.UseShellExecute        = $false
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError  = $true
    $psi.CreateNoWindow         = $true

    $p      = New-Object System.Diagnostics.Process
    $p.StartInfo = $psi
    $sbOut  = New-Object System.Text.StringBuilder
    $sbErr  = New-Object System.Text.StringBuilder
    $subs   = @()
    $code   = 1

    try {
        $subs += Register-ObjectEvent -InputObject $p -EventName OutputDataReceived `
                     -MessageData $sbOut -Action {
                         if ($null -ne $EventArgs.Data) { [void]$Event.MessageData.AppendLine($EventArgs.Data) }
                     }
        $subs += Register-ObjectEvent -InputObject $p -EventName ErrorDataReceived `
                     -MessageData $sbErr -Action {
                         if ($null -ne $EventArgs.Data) { [void]$Event.MessageData.AppendLine($EventArgs.Data) }
                     }

        [void]$p.Start()
        $p.BeginOutputReadLine()
        $p.BeginErrorReadLine()

        # Wait in short slices rather than one long WaitForExit, so the window can
        # show that it is still alive. These calls capture their output instead of
        # printing it, so without a heartbeat the installer sits on a single line
        # for minutes and is indistinguishable from a hang - which is exactly why
        # the Ollama freeze went unnoticed for as long as it did.
        $sw       = [System.Diagnostics.Stopwatch]::StartNew()
        $dots     = 0
        $timedOut = $false
        while (-not $p.WaitForExit(500)) {
            if ($sw.Elapsed.TotalSeconds -ge $TimeoutSec) {
                try { $p.Kill() } catch {}
                [void]$sbErr.AppendLine("PSAP: '$Exe' did not finish within $TimeoutSec seconds and was stopped.")
                $timedOut = $true
                break
            }
            if ($sw.Elapsed.TotalSeconds -ge 3) {
                if ($dots -eq 0) { Write-Host "  still working " -NoNewline -ForegroundColor DarkGray }
                if ($dots % 4  -eq 0) { Write-Host '.' -NoNewline -ForegroundColor DarkGray }
                $dots++
            }
        }
        if ($dots -gt 0) { Write-Host '' }     # close the dotted line
        if (-not $timedOut) {
            Start-Sleep -Milliseconds 200      # let the readers flush the last lines
            $code = $p.ExitCode
        }
    } catch {
        [void]$sbErr.AppendLine("$_")
    } finally {
        foreach ($s in $subs) {
            Unregister-Event -SubscriptionId $s.Id -ErrorAction SilentlyContinue
            Remove-Job -Id $s.Id -Force -ErrorAction SilentlyContinue
        }
        $p.Dispose()
    }

    $out = $sbOut.ToString()
    $err = $sbErr.ToString()
    return [pscustomobject]@{ ExitCode = $code; Out = $out; Err = $err; All = ($out + $err) }
}

function Last-Line ($text) {
    $lines = ("$text" -split "`n") | Where-Object { $_.Trim() }
    if ($lines) { return ($lines | Select-Object -Last 1).Trim() }
    return ''
}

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

    $r = Invoke-Native $exe @('-c', "import sys; print('%d.%d' % sys.version_info[:2])")
    if ($r.ExitCode -ne 0 -or -not $r.Out.Trim()) { return $null }

    $parts = $r.Out.Trim().Split('.')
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
        foreach ($line in ((Invoke-Native $pyExe @('-0p')).All -split "`n")) {
            if ("$line" -match '([A-Za-z]:\\[^\r\n]*python\.exe)') { $candidates.Add($Matches[1]) }
        }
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
    return ((Invoke-Native $py @('-c', 'import sys')).ExitCode -eq 0)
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
    # No -q here. This step downloads and builds wheels for minutes at a time, and
    # quiet mode makes that stretch look like a frozen window. pip's own progress
    # output is the cheapest possible proof that something is still happening.
    & $py -m pip install --disable-pip-version-check -r $reqFile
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
$ow = Invoke-Native $VenvPy @('-c', 'import whisper')
$fw = Invoke-Native $VenvPy @('-c', 'from faster_whisper import WhisperModel')

if     ($ow.ExitCode -eq 0) { Good "voice input available (openai-whisper)" }
elseif ($fw.ExitCode -eq 0) { Good "voice input available (faster-whisper - openai-whisper will not load here)" }
else {
    Warn "voice input unavailable - neither speech backend will load."
    Warn "  Sample calls and typed calls are unaffected; only the microphone is."
    if (($ow.All + $fw.All) -match 'Application Control policy') {
        Warn "  Cause: Windows Smart App Control is blocking unsigned binaries."
        Warn "  It is in Windows Security > App & browser control. Turning it off is"
        Warn "  PERMANENT - Windows cannot re-enable it without a system reset."
    } else {
        Warn "  openai-whisper: $(Last-Line $ow.All)"
        Warn "  faster-whisper: $(Last-Line $fw.All)"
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
        try {
            Invoke-Native 'git' @('lfs', 'install') | Out-Null
            Invoke-Native 'git' @('lfs', 'pull')    | Out-Null
        } finally { Pop-Location }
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

# 90s, not the 15-minute default: `ollama list` answers in under a second on a
# healthy machine, so anything longer is a fault worth surfacing quickly rather
# than something worth waiting out.
if ((Invoke-Native 'ollama' @('list') -TimeoutSec 90).ExitCode -ne 0) {
    Warn "starting the Ollama background server"
    Start-Process -FilePath 'ollama' -ArgumentList 'serve' -WindowStyle Hidden
    Start-Sleep -Seconds 6
}

$models = (Invoke-Native 'ollama' @('list') -TimeoutSec 90).All
if ($models -match 'gemma3:4b') {
    Good "gemma3:4b already downloaded"
} else {
    Warn "downloading gemma3:4b (~3.3 GB, one time)"
    # Not through Invoke-Native: the pull prints a live progress bar, and
    # capturing it would leave the user staring at a frozen screen for minutes.
    & ollama pull gemma3:4b
    if ($LASTEXITCODE -ne 0) { Die "downloading the model failed - check your internet connection and re-run." }
}
# The app asks Ollama for the tag `gemma3:7b`, which is an alias. Checking only that the
# alias EXISTS is what let this machine run the 1B for weeks while every report said
# "Gemma 3": an older install had pointed gemma3:7b at the 1B weights, so this line saw
# the tag, skipped, and the 4B sat on disk unused. Compare the digests instead — if the
# alias resolves to anything other than gemma3:4b, repoint it.
$aliasDigest = ((Invoke-Native 'ollama' @('list') -TimeoutSec 90).All -split "`n" |
                Where-Object { $_ -match '^gemma3:7b\s+(\S+)' } |
                ForEach-Object { $Matches[1] } | Select-Object -First 1)
$targetDigest = ((Invoke-Native 'ollama' @('list') -TimeoutSec 90).All -split "`n" |
                 Where-Object { $_ -match '^gemma3:4b\s+(\S+)' } |
                 ForEach-Object { $Matches[1] } | Select-Object -First 1)
if (-not $aliasDigest -or ($targetDigest -and $aliasDigest -ne $targetDigest)) {
    Warn "gemma3:7b was missing or pointed at the wrong weights - repointing it at gemma3:4b"
    Invoke-Native 'ollama' @('cp', 'gemma3:4b', 'gemma3:7b') | Out-Null
}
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
                if ($LASTEXITCODE -ne 0) {
                    # emergency-dashboard/frontend pins react-scripts 5.0.1, whose
                    # peerOptional typescript is "^3.2.1 || ^4" while the project
                    # itself asks for ^5.9. npm 7+ treats that as fatal. The pair
                    # works fine together - CRA just never widened the range - so
                    # retry the way the npm error message itself recommends.
                    Warn "peer-dependency conflict - retrying with --legacy-peer-deps"
                    & npm install --no-fund --no-audit --loglevel=error --legacy-peer-deps
                }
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
