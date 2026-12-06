# The switches of Harbor's Sentry that need administrator rights. Run by a RUN-*.cmd at the PC, or by the Codebase
# Manager's elevation helper after you approve it with your fingerprint in the Dispatch app (Security page).
#
#   -PortScan on|off   Windows Firewall logs the packets it drops (on) or stops (off). Sentry's port-scan watch reads
#                      that log. Nothing is opened or closed. (Set-NetFirewallProfile -All -LogBlocked True|False)
#   -Blocking on|off   Sentry blocks the addresses it bans at Windows Firewall (on), or only records them (off).
#                      One line of D:\Guardian\sentinel\server.env: SENTRY_ENFORCE=1 or 0. Harbor is restarted.
#   -Link              Lets the Security page show and manage Sentry: makes sure server.env names the manager's
#                      attack log (SENTRY_WEBLOG) and the shared folder (SENTRY_CONTROL). Harbor is restarted.
#
# server.env is copied to server.env.bak-<date-time> before its first change, no other line is touched, and its
# contents are never shown. Harbor is restarted only when server.env changed (DNS for the home pauses a few seconds).
# To undo: run it again with the other word, or restore the copy and run deploy\windows\restart-server.ps1 elevated.
param([ValidateSet('on', 'off', '')][string]$PortScan = '',
      [ValidateSet('on', 'off', '')][string]$Blocking = '',
      [switch]$Link)
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    Write-Host "This needs administrator rights. Approve the Windows prompt; the work then runs in a new window."
    $again = "-NoExit -NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`""
    if ($PortScan) { $again += " -PortScan $PortScan" }
    if ($Blocking) { $again += " -Blocking $Blocking" }
    if ($Link) { $again += ' -Link' }
    try { Start-Process powershell -Verb RunAs -ArgumentList $again }
    catch { Write-Host "The prompt was declined or could not open. Nothing was changed." }
    Start-Sleep -Seconds 6
    exit 1
}
$ErrorActionPreference = 'Stop'
$stamp = Get-Date -Format yyyyMMdd-HHmmss
$log = "D:\_migration\harbor-sentry-switch-$stamp.log"
function Say($m) { Write-Output $m; Add-Content -LiteralPath $log -Value $m -Encoding UTF8 }
$envFile = 'D:\Guardian\sentinel\server.env'
$restart = 'D:\salavage\AI-Cyberdeck\guardian-platform\deploy\windows\restart-server.ps1'
$attacks = 'D:\salavage\codebase-manager\data\security\attacks.jsonl'
$control = 'D:\salavage\codebase-manager\data\security\harbor'
Say "=== Harbor Sentry switches, $(Get-Date) ==="
if (-not ($PortScan -or $Blocking -or $Link)) { Say "Nothing was asked for (-PortScan on|off, -Blocking on|off, -Link)."; exit 1 }
if (-not (Test-Path $envFile)) { Say "Not found: $envFile. Nothing was changed."; exit 1 }
if (-not (Test-Path $restart)) { Say "Not found: $restart. Nothing was changed."; exit 1 }

if ($PortScan) {
    $want = if ($PortScan -eq 'on') { 'True' } else { 'False' }
    Set-NetFirewallProfile -All -LogBlocked $want
    Get-NetFirewallProfile | ForEach-Object { Say "Windows Firewall, $($_.Name): logging dropped packets = $($_.LogBlocked)" }
}

# One line of server.env: add it, or change its value. Written as the file is (its line endings, no byte-order mark).
$script:text = [IO.File]::ReadAllText($envFile)
$script:changed = $false
$eol = if ($script:text.Contains("`r`n")) { "`r`n" } else { "`n" }
function Set-Line([string]$name, [string]$value, [bool]$keepExisting) {
    $rx = [regex]("(?m)^[ \t]*" + [regex]::Escape($name) + "[ \t]*=[^\r\n]*")
    $m = $rx.Match($script:text)
    if ($m.Success) {
        if ($keepExisting) { Say "server.env already has a $name line; it was left as it is."; return }
        $line = "$name=$value"
        if ($m.Value -eq $line) { Say "server.env already says $line."; return }
        $script:text = $script:text.Substring(0, $m.Index) + $line + $script:text.Substring($m.Index + $m.Length)
        Say "Changed in server.env: $line"
    } else {
        if ($script:text.Length -gt 0 -and -not $script:text.EndsWith("`n")) { $script:text += $eol }
        $script:text += "$name=$value$eol"
        Say "Added to server.env: $name=$value"
    }
    $script:changed = $true
}
if ($Link) {
    Set-Line 'SENTRY_WEBLOG' $attacks $true
    Set-Line 'SENTRY_CONTROL' $control $true
    if (-not (Test-Path $control)) { New-Item -ItemType Directory -Path $control -Force | Out-Null }
}
if ($Blocking) { Set-Line 'SENTRY_ENFORCE' $(if ($Blocking -eq 'on') { '1' } else { '0' }) $false }

if ($script:changed) {
    Copy-Item -LiteralPath $envFile -Destination "$envFile.bak-$stamp"
    Say "Copy kept: $envFile.bak-$stamp"
    [IO.File]::WriteAllText($envFile, $script:text, (New-Object Text.UTF8Encoding($false)))
    Say "Restarting the Harbor server (DNS for the home pauses for a few seconds)..."
    & powershell -NoProfile -ExecutionPolicy Bypass -File $restart 2>&1 | ForEach-Object { Say "    $_" }
    $ok = $false
    try { $ok = (Invoke-WebRequest -Uri 'http://127.0.0.1:8080/api/health' -UseBasicParsing -TimeoutSec 8).StatusCode -eq 200 } catch {}
    if ($ok) { Say "Harbor answers again." }
    else {
        Say "Harbor does not answer on port 8080 yet. See D:\Guardian\sentinel\logs\server.log; to go back, restore $envFile.bak-$stamp and run restart-server.ps1."
        Say "Log: $log"
        exit 2
    }
} else {
    Say "server.env did not need changing; Harbor was not restarted."
}
Say "Done. Log: $log"
exit 0
