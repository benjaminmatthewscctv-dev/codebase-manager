<#
.SYNOPSIS
  Bootstrap a mirrored Dispatch folder on this PC.
.DESCRIPTION
  Runs entirely relative to its own Dispatch\ folder (works on any drive/path):
    1. Checks prerequisites (Python 3, Ollama, WSL2, optional Tailscale).
    2. Optionally pulls missing Ollama models from models.txt (skip with -SkipModels).
    3. Imports desk\agent-desk.tar into WSL2 at desk\ if present and not yet registered (skip with -SkipDesk).
    4. Registers/updates the "Codebase Manager" logon Scheduled Task to run from this Dispatch\ folder and starts it.
    5. Rebuilds the codebase index.
#>
param(
  [switch]$SkipModels,
  [switch]$SkipDesk,
  [switch]$SkipTask
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
Write-Host "=== Dispatch Bootstrap ===" -ForegroundColor Cyan
Write-Host "Dispatch folder: $Root"

# 1. Prerequisites
$py = (Get-Command python.exe -ErrorAction SilentlyContinue).Source
if (-not $py) { throw "Python 3 was not found on PATH. Install Python 3.10+ first." }
$pyw = Join-Path (Split-Path -Parent $py) 'pythonw.exe'
if (-not (Test-Path $pyw)) { $pyw = $py }
Write-Host "Python: $py"

$ollama = (Get-Command ollama.exe -ErrorAction SilentlyContinue).Source
if ($ollama) { Write-Host "Ollama: $ollama" } else { Write-Warning "Ollama not found on PATH. Install Ollama for local AI models." }

# Ensure standard subdirectories exist
foreach ($sub in @('data', 'workroom', 'desk', 'scripts')) {
  $p = Join-Path $Root $sub
  if (-not (Test-Path $p)) { New-Item -ItemType Directory -Force -Path $p | Out-Null }
}

# 2. Ollama models
$modelsFile = Join-Path $Root 'models.txt'
if (-not $SkipModels -and $ollama -and (Test-Path $modelsFile)) {
  Write-Host "`nChecking Ollama models from models.txt..." -ForegroundColor Cyan
  $have = @()
  try { $have = (& ollama list 2>$null | Select-Object -Skip 1 | ForEach-Object { ($_ -split '\s+')[0] }) } catch {}
  foreach ($line in Get-Content $modelsFile) {
    $m = $line.Trim()
    if (-not $m -or $m.StartsWith('#')) { continue }
    if ($have -contains $m) {
      Write-Host "  [ok] $m"
    } else {
      Write-Host "  [pull] $m ..."
      & ollama pull $m
    }
  }
}

# 3. WSL2 Virtual Desk ("agent-desk")
$tar = Join-Path $Root 'desk\agent-desk.tar'
$deskDir = Join-Path $Root 'desk'
if (-not $SkipDesk -and (Get-Command wsl.exe -ErrorAction SilentlyContinue)) {
  $distros = (& wsl.exe -l -q 2>$null) -replace "`0", "" | ForEach-Object { $_.Trim() } | Where-Object { $_ }
  if ($distros -contains 'agent-desk') {
    Write-Host "`nWSL2 distro 'agent-desk' is already registered on this PC." -ForegroundColor Green
  } elseif (Test-Path $tar) {
    Write-Host "`nImporting WSL2 'agent-desk' from $tar into $deskDir ..." -ForegroundColor Cyan
    & wsl.exe --import agent-desk $deskDir $tar --version 2
    Write-Host "Imported 'agent-desk' successfully." -ForegroundColor Green
  } else {
    Write-Host "`nNo desk\agent-desk.tar found; run 'python cbm.py desk setup' when you want to create the Virtual Desk."
  }
}

# 4. Scheduled Task ("Codebase Manager")
if (-not $SkipTask) {
  Write-Host "`nRegistering Scheduled Task 'Codebase Manager' -> $Root\cbm.py ..." -ForegroundColor Cyan
  $taskName = 'Codebase Manager'
  $cbmPy = Join-Path $Root 'cbm.py'
  $action = New-ScheduledTaskAction -Execute $pyw -Argument "`"$cbmPy`" keep run" -WorkingDirectory $Root
  $trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
  $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew
  Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
  Start-ScheduledTask -TaskName $taskName
  Start-Sleep -Seconds 3
  & $py $cbmPy keep status
}

# 5. Rebuild index
Write-Host "`nRebuilding workspace index..." -ForegroundColor Cyan
& $py (Join-Path $Root 'cbm.py') index

Write-Host "`nDone! Open http://127.0.0.1:8765" -ForegroundColor Green
