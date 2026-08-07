# Run the 154-report Delhi FIR test, start to finish, in one command.
#
#   powershell -ExecutionPolicy Bypass -File D:\PSAP\psap\run_fir_test.ps1
#
# Safe to run repeatedly: the test saves after every report and resumes from wherever
# it stopped, so a reboot, a power cut or a closed window costs only the report in
# flight. Re-running is always the right response to an interruption.

$ErrorActionPreference = 'Continue'

# Derived from this file's own location. These were hardcoded to `E:\PSAP\...`, a drive
# and layout that predate the repository merge, so every path here was wrong and the
# launcher could not run at all on the machine it was written for.
$Root    = Split-Path -Parent $MyInvocation.MyCommand.Path
$Py      = Join-Path $Root 'call-agent\.venv\Scripts\python.exe'
$Script  = Join-Path $Root 'docs\analysis-2026-07\scripts\fir_agent1_test.py'
$Results = Join-Path $Root 'docs\analysis-2026-07\results\private\fir_agent1_results_v3_spellingfix.csv'
$Ollama  = 'C:\Users\ajeet\AppData\Local\Programs\Ollama\ollama.exe'

Write-Host ''
Write-Host '===============================================' -ForegroundColor Cyan
Write-Host '  Delhi FIR test - 154 real police reports'      -ForegroundColor Cyan
Write-Host '  Takes about 4 hours. Leave the laptop alone.'  -ForegroundColor Cyan
Write-Host '===============================================' -ForegroundColor Cyan
Write-Host ''

# --- memory check, because this is what has actually gone wrong before -------------
# The model needs roughly 3 GB. Below that Ollama cannot allocate its weights and every
# request returns HTTP 500 - which used to be recorded as 154 wrong answers.
$avail = [math]::Round((Get-Counter '\Memory\Available MBytes').CounterSamples[0].CookedValue / 1024, 2)
Write-Host "Memory available: $avail GB (the model needs about 3 GB)"
if ($avail -lt 2.5) {
    Write-Host ''
    Write-Host 'NOT ENOUGH MEMORY.' -ForegroundColor Red
    Write-Host 'Close browsers and any other applications, then run this again.'
    Write-Host 'The biggest consumers right now:'
    Get-Process | Sort-Object WorkingSet64 -Descending | Select-Object -First 6 `
        @{n='RAM_MB';e={[math]::Round($_.WorkingSet64/1MB)}}, ProcessName |
        Format-Table -AutoSize | Out-String | Write-Host
    Read-Host 'Press Enter to close'
    exit 1
}

# --- make sure the model server is up ---------------------------------------------
$up = $false
try { Invoke-RestMethod -Uri 'http://localhost:11434/api/tags' -TimeoutSec 3 | Out-Null; $up = $true } catch {}
if (-not $up) {
    Write-Host 'Starting Ollama...'
    Start-Process -FilePath $Ollama -ArgumentList 'serve' -WindowStyle Hidden
    foreach ($i in 1..25) {
        try { Invoke-RestMethod -Uri 'http://localhost:11434/api/tags' -TimeoutSec 3 | Out-Null; $up = $true; break }
        catch { Start-Sleep -Seconds 2 }
    }
}
if (-not $up) {
    Write-Host 'Ollama would not start. Open a terminal and run:  ollama serve' -ForegroundColor Red
    Read-Host 'Press Enter to close'
    exit 1
}
Write-Host 'Ollama is running.'

if (Test-Path $Results) {
    $done = (Import-Csv $Results).Count
    Write-Host "Already done: $done of 154 - resuming from there."
}

Write-Host ''
Write-Host 'Running. You can leave this window open and walk away.' -ForegroundColor Green
Write-Host ''

& $Py $Script

Write-Host ''
Write-Host '===============================================' -ForegroundColor Cyan
Write-Host '  Finished. The line that matters is:'           -ForegroundColor Cyan
Write-Host "     2. type == 'accident'  :  ???/154"          -ForegroundColor Cyan
Write-Host '  148 is the confirmed baseline (measured 1 Aug).' -ForegroundColor Cyan
Write-Host '  146-148 is normal run-to-run variation.'       -ForegroundColor Cyan
Write-Host '  Copy the summary above and keep it with the run notes.' -ForegroundColor Cyan
Write-Host '===============================================' -ForegroundColor Cyan
Write-Host ''
Read-Host 'Press Enter to close'
