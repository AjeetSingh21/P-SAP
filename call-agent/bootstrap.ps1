# =====================================================================
#  PSAP Call Agent - FULLY AUTOMATIC setup + launch for Windows 11.
#  Installs Python, Ollama, all Python packages, the local model,
#  then opens the browser and starts the app. Re-running is safe
#  (it skips anything already installed).
#  You normally start this by double-clicking START_HERE.bat.
# =====================================================================
Set-Location -Path $PSScriptRoot

function Refresh-Path {
    $m = [Environment]::GetEnvironmentVariable("Path", "Machine")
    $u = [Environment]::GetEnvironmentVariable("Path", "User")
    $env:Path = "$m;$u"
}
function Have($cmd) { [bool](Get-Command $cmd -ErrorAction SilentlyContinue) }

function Invoke-NativeQuiet ($exe, [string[]]$argList, [int]$timeoutSec = 300) {
    <#
      Run a native exe, wait for the PROCESS, and hand back only its exit code.

      Not `& ollama list *> $null` and not `... | Out-Null`. `ollama list` and
      `ollama cp` both start the Ollama background server when one is not already
      up, and that server inherits the output pipe and holds it open for as long
      as it lives - which is forever. PowerShell redirection waits for the PIPE to
      close rather than for the command to exit, so either line could freeze this
      installer indefinitely: no output, no CPU, and no child process left to
      point at, because the ollama command itself had already exited. Waiting on
      the process with a timeout cannot deadlock that way.

      Arguments are joined with spaces, so pass simple tokens only (no embedded
      spaces) - which is all this script needs.
    #>
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName               = $exe
    $psi.Arguments              = ($argList -join ' ')
    $psi.UseShellExecute        = $false
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError  = $true
    $psi.CreateNoWindow         = $true

    $p    = New-Object System.Diagnostics.Process
    $p.StartInfo = $psi
    $subs = @()
    $code = 1
    try {
        # Drain both streams, so a chatty command cannot fill a pipe buffer and stall.
        $subs += Register-ObjectEvent -InputObject $p -EventName OutputDataReceived -Action {}
        $subs += Register-ObjectEvent -InputObject $p -EventName ErrorDataReceived  -Action {}
        [void]$p.Start()
        $p.BeginOutputReadLine()
        $p.BeginErrorReadLine()
        if ($p.WaitForExit($timeoutSec * 1000)) { $code = $p.ExitCode }
        else { try { $p.Kill() } catch {} }
    } catch {
        $code = 1
    } finally {
        foreach ($s in $subs) {
            Unregister-Event -SubscriptionId $s.Id -ErrorAction SilentlyContinue
            Remove-Job -Id $s.Id -Force -ErrorAction SilentlyContinue
        }
        $p.Dispose()
    }
    return $code
}

Write-Host ""
Write-Host "=====================================================" -ForegroundColor Cyan
Write-Host "   PSAP Call Agent - automatic setup" -ForegroundColor Cyan
Write-Host "   First run installs everything (about 10-20 min)."   -ForegroundColor Cyan
Write-Host "   A browser opens when ready. Keep this window OPEN."  -ForegroundColor Cyan
Write-Host "=====================================================" -ForegroundColor Cyan
Write-Host ""

# 0. winget (App Installer) - built into Windows 11
if (-not (Have winget)) {
    Write-Host "[X] 'winget' is missing. Open the Microsoft Store, install 'App Installer'," -ForegroundColor Red
    Write-Host "    then double-click START_HERE.bat again." -ForegroundColor Red
    Read-Host "Press Enter to close"; exit 1
}

# 1. Python 3.11
if (-not (Have python)) {
    Write-Host "[1/5] Installing Python 3.11 ..." -ForegroundColor Yellow
    winget install -e --id Python.Python.3.11 --scope user --silent `
        --accept-source-agreements --accept-package-agreements
    Refresh-Path
} else { Write-Host "[1/5] Python already installed." -ForegroundColor Green }

$py = $null
foreach ($c in @("python", "py")) { if (Have $c) { $py = (Get-Command $c).Source; break } }
if (-not $py) {
    $guess = Join-Path $env:LOCALAPPDATA "Programs\Python\Python311\python.exe"
    if (Test-Path $guess) { $py = $guess }
}
if (-not $py) {
    Write-Host "[X] Python was installed but isn't visible yet. Close this window and" -ForegroundColor Red
    Write-Host "    double-click START_HERE.bat one more time." -ForegroundColor Red
    Read-Host "Press Enter to close"; exit 1
}

# 2. Ollama (runs the local model)
if (-not (Have ollama)) {
    Write-Host "[2/5] Installing Ollama ..." -ForegroundColor Yellow
    winget install -e --id Ollama.Ollama --silent `
        --accept-source-agreements --accept-package-agreements
    Refresh-Path
    Start-Sleep -Seconds 5
} else { Write-Host "[2/5] Ollama already installed." -ForegroundColor Green }

# make sure the Ollama background server is up
$ollamaUp = ((Invoke-NativeQuiet 'ollama' @('list') 90) -eq 0)
if (-not $ollamaUp) {
    Start-Process -FilePath "ollama" -ArgumentList "serve" -WindowStyle Hidden
    Start-Sleep -Seconds 6
}

# 3. Python environment + packages
Write-Host "[3/5] Creating environment and installing packages (a few minutes) ..." -ForegroundColor Yellow

# A .venv copied from another machine - or restored from a backup, or committed by
# accident - still has a working-LOOKING Scripts\python.exe. Its pyvenv.cfg points at
# a base interpreter that does not exist here, so every call dies with
# "No Python at '<some other user>\python.exe'". Testing only that the file exists is
# what lets that through, and it aborts the install with a message naming a stranger's
# home directory. Test that the interpreter actually RUNS. Same check as setup.ps1.
function Test-VenvHealthy ($venvDir) {
    $vpy = Join-Path $venvDir 'Scripts\python.exe'
    $cfg = Join-Path $venvDir 'pyvenv.cfg'
    if (-not (Test-Path $vpy)) { return $false }
    if (-not (Test-Path $cfg)) { return $false }
    foreach ($line in (Get-Content $cfg)) {
        if ("$line" -match '^\s*home\s*=\s*(.+?)\s*$') {
            if (-not (Test-Path $Matches[1])) { return $false }   # base interpreter gone
        }
    }
    & $vpy -c 'import sys' *> $null
    return ($LASTEXITCODE -eq 0)
}

if (-not (Test-VenvHealthy ".\.venv")) {
    if (Test-Path ".\.venv") {
        Write-Host "    existing environment is unusable - rebuilding it" -ForegroundColor Yellow
        Remove-Item -Recurse -Force ".\.venv"
    }
    & $py -m venv .venv
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[X] Could not create the Python environment." -ForegroundColor Red
        Read-Host "Press Enter to close"; exit 1
    }
}
$venvPy = ".\.venv\Scripts\python.exe"
& $venvPy -m pip install --upgrade pip | Out-Null
& $venvPy -m pip install -r requirements-windows.txt
if ($LASTEXITCODE -ne 0) {
    Write-Host "[X] Installing Python packages failed (see messages above)." -ForegroundColor Red
    Read-Host "Press Enter to close"; exit 1
}

# 4. Local model (one-time download)
Write-Host "[4/5] Downloading the local model gemma3 (~3.3 GB, one time) ..." -ForegroundColor Yellow
& ollama pull gemma3:4b
if ($LASTEXITCODE -ne 0) {
    Write-Host "[X] Downloading the model failed. Check your internet and try again." -ForegroundColor Red
    Read-Host "Press Enter to close"; exit 1
}
Invoke-NativeQuiet 'ollama' @('cp', 'gemma3:4b', 'gemma3:7b') 90 | Out-Null

# 5. Open the browser, then start the server (config sets headless, so we open it)
Write-Host "[5/5] Starting the app - a browser tab will open in a few seconds ..." -ForegroundColor Green
Start-Job { Start-Sleep -Seconds 12; Start-Process "http://localhost:8501" } | Out-Null
& $venvPy -m streamlit run frontend\streamlit_app.py
