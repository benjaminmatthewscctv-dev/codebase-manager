<#
.SYNOPSIS
  Export the live WSL2 "agent-desk" VM into Dispatch\desk\agent-desk.tar before mirroring Dispatch to another PC.
#>
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Out = Join-Path $Root 'desk\agent-desk.tar'
$Tmp = "$Out.tmp"

New-Item -ItemType Directory -Force -Path (Split-Path -Parent $Out) | Out-Null
Write-Host "Terminating 'agent-desk' cleanly before export..." -ForegroundColor Cyan
& wsl.exe --terminate agent-desk 2>$null
Start-Sleep -Seconds 1

Write-Host "Exporting 'agent-desk' to $Out ..." -ForegroundColor Cyan
if (Test-Path $Tmp) { Remove-Item -Force $Tmp }
& wsl.exe --export agent-desk $Tmp
if ($LASTEXITCODE -ne 0) { throw "wsl --export failed with exit code $LASTEXITCODE" }
Move-Item -Force $Tmp $Out
$mb = [math]::Round((Get-Item $Out).Length / 1MB, 1)
Write-Host "Exported $Out ($mb MB). Ready to mirror!" -ForegroundColor Green
