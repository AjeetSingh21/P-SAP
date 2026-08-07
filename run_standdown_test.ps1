# Run the 158-record Bengaluru STAND-DOWN test, start to finish, in one command.
#
#   powershell -ExecutionPolicy Bypass -File D:\PSAP\psap\run_standdown_test.ps1
#
# The question it answers is the one nothing else in this project asks: given a real
# police record in which NOBODY WAS HURT, does the system decline to send an ambulance?
#
# Safe to run repeatedly: the test saves after every record and resumes from wherever it
# stopped, so a reboot, a power cut or a closed window costs only the record in flight.
# Re-running is always the right response to an interruption.

$ErrorActionPreference = 'Continue'

$Root    = Split-Path -Parent $MyInvocation.MyCommand.Path
$Py      = Join-Path $Root 'call-agent\.venv\Scripts\python.exe'
$Script  = Join-Path $Root 'docs\analysis-2026-07\scripts\bengaluru_standdown_test.py'
$Results = Join-Path $Root 'docs\analysis-2026-07\results\private\bengaluru_standdown_results.csv'
$Ollama  = 'C:\Users\ajeet\AppData\Local\Programs\Ollama\ollama.exe'
$Total   = 158

Write-Host ''
Write-Host '=================================================' -ForegroundColor Cyan
Write-Host '  Bengaluru STAND-DOWN test - 158 no-injury FIRs'  -ForegroundColor Cyan
Write-Host '  Does it decline to send an ambulance?'           -ForegroundColor Cyan
Write-Host '  Takes about 4 hours. Leave the laptop alone.'    -ForegroundColor Cyan
Write-Host '=================================================' -ForegroundColor Cyan
Write-Host ''

# --- memory check, because this is what has actually gone wrong before ---------------
# The model needs roughly 3 GB. Below that Ollama cannot allocate its weights and every
# request returns HTTP 500. The test aborts after 5 consecutive failures and writes
# nothing, so a starved run cannot poison the results - but it also cannot produce any,
# so there is no point starting one.
$avail = [math]::Round((Get-Counter '\Memory\Available MBytes').CounterSamples[0].CookedValue / 1024, 2)
Write-Host "Memory available: $avail GB (the model needs about 3 GB)"
if ($avail -lt 2.5) {
    Write-Host ''
    Write-Host 'NOT ENOUGH MEMORY.' -ForegroundColor Red
    Write-Host 'Close Edge, VS Code and anything else, then run this again.'
    Write-Host 'The biggest consumers right now:'
    Get-Process | Sort-Object WorkingSet64 -Descending | Select-Object -First 8 `
        @{n='RAM_MB';e={[math]::Round($_.WorkingSet64/1MB)}}, ProcessName |
        Format-Table -AutoSize | Out-String | Write-Host
    Read-Host 'Press Enter to close'
    exit 1
}

# --- make sure the model server is up -----------------------------------------------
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
    Write-Host "Already done: $done of $Total - resuming from there."
}

Write-Host ''
Write-Host 'Running. You can leave this window open and walk away.' -ForegroundColor Green
Write-Host ''

$env:PYTHONIOENCODING = 'utf-8'      # the summary prints Kannada; cp1252 would crash on it
& $Py $Script 0

Write-Host ''
Write-Host '=================================================' -ForegroundColor Cyan
Write-Host '  Finished. The line that matters is:'             -ForegroundColor Cyan
Write-Host '     1. NO ambulance dispatched : ???/158'         -ForegroundColor Cyan
Write-Host ''
Write-Host '  There is no baseline yet - this measurement has' -ForegroundColor Cyan
Write-Host '  never been made. Anything below 100% is a crew'  -ForegroundColor Cyan
Write-Host '  sent to a drunk-driving checkpoint.'             -ForegroundColor Cyan
Write-Host ''
Write-Host '  Copy the summary above and keep it with the run notes.'   -ForegroundColor Cyan
Write-Host '=================================================' -ForegroundColor Cyan
Write-Host ''
Read-Host 'Press Enter to close'
