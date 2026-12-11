# Needs administrator rights. Started without them (double-clicked, "Run with PowerShell", or typed in an ordinary
# window) it asks Windows for them and starts itself again in a new window; it no longer just stops.
# Lets Harbor's Sentry watch what the Codebase Manager's phone listeners refuse (Tailscale, home network, and the
# public Tailscale Funnel address), so those attempts are scored, traced and pushed like attacks on Harbor itself.
#
# What this does, and nothing else:
#   1. Copies D:\Guardian\sentinel\server.env to server.env.bak-<date-time> (as earlier changes did).
#   2. Adds ONE line to server.env, if it is not there yet:
#        SENTRY_WEBLOG=D:\salavage\codebase-manager\data\security\attacks.jsonl
#      Harbor only reads that file. No other line of server.env is changed, and its contents are not shown.
#   3. Restarts the Harbor server with its own script (deploy\windows\restart-server.ps1), because Harbor reads
#      server.env only when it starts. Harbor also answers DNS for the home, so lookups pause for a few seconds.
#   With -LogDrops it does one more thing first: tells Windows Firewall to log the packets it drops, which is what
#   Sentry's port-scan watch reads (Set-NetFirewallProfile -All -LogBlocked True). Nothing is opened or closed.
#
# To undo: delete the SENTRY_WEBLOG line from server.env and run restart-server.ps1 again (elevated).
#          For -LogDrops: Set-NetFirewallProfile -All -LogBlocked False
param([switch]$LogDrops)
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    Write-Host "This needs administrator rights. Approve the Windows prompt; the work then runs in a new window."
    $again = "-NoExit -NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`""
    if ($LogDrops) { $again += ' -LogDrops' }
    try { Start-Process powershell -Verb RunAs -ArgumentList $again }
    catch { Write-Host "The prompt was declined or could not open. Nothing was changed." }
    Start-Sleep -Seconds 6
    exit
}
$ErrorActionPreference = 'Stop'
$stamp = Get-Date -Format yyyyMMdd-HHmmss
$log = "D:\_migration\harbor-watch-dispatch-$stamp.log"
function Say($m){ $m | Out-String -Width 200 | ForEach-Object { $_.TrimEnd() } | Tee-Object $log -Append }
$envFile = 'D:\Guardian\sentinel\server.env'
$attacks = 'D:\salavage\codebase-manager\data\security\attacks.jsonl'
$restart = 'D:\salavage\AI-Cyberdeck\guardian-platform\deploy\windows\restart-server.ps1'
Say "=== Harbor watches the dispatcher's phone listeners, $(Get-Date) ==="
if (-not (Test-Path $envFile)) { Say "Not found: $envFile. Nothing was changed."; exit 1 }
if (-not (Test-Path $restart)) { Say "Not found: $restart. Nothing was changed."; exit 1 }

if ($LogDrops) {
    Set-NetFirewallProfile -All -LogBlocked True
    Say "Windows Firewall now logs dropped packets:"
    Get-NetFirewallProfile | ForEach-Object { Say "    $($_.Name): LogBlocked=$($_.LogBlocked)  file=$($_.LogFileName)" }
}

$lines = @(Get-Content -LiteralPath $envFile)
$has = $lines | Where-Object { $_ -match '^\s*SENTRY_WEBLOG\s*=' }
if ($has) {
    Say "server.env already names a SENTRY_WEBLOG file; it was left as it is."
} else {
    Copy-Item -LiteralPath $envFile -Destination "$envFile.bak-$stamp"
    Say "Copy kept: $envFile.bak-$stamp"
    # Written as the file is: no byte-order mark, and its own line endings (Harbor's launcher reads plain text).
    $text = [IO.File]::ReadAllText($envFile)
    $eol = if ($text.Contains("`r`n")) { "`r`n" } else { "`n" }
    if ($text.Length -gt 0 -and -not $text.EndsWith("`n")) { $text += $eol }
    $text += "SENTRY_WEBLOG=$attacks$eol"
    [IO.File]::WriteAllText($envFile, $text, (New-Object Text.UTF8Encoding($false)))
    Say "Added to server.env: SENTRY_WEBLOG=$attacks"
}
if (-not (Test-Path $attacks)) {
    Say "Note: $attacks does not exist yet. The Codebase Manager makes it when it starts with its security log;"
    Say "      Sentry starts reading it as soon as it is there."
}

Say "Restarting the Harbor server (DNS for the home pauses for a few seconds)..."
& powershell -NoProfile -ExecutionPolicy Bypass -File $restart 2>&1 | ForEach-Object { Say "    $_" }
$ok = $false
try { $ok = (Invoke-WebRequest -Uri 'http://127.0.0.1:8080/api/health' -UseBasicParsing -TimeoutSec 5).StatusCode -eq 200 } catch {}
Say $(if ($ok) { "Harbor answers again. Sentry's status (Harbor > Sentry, or GET /api/f/sentry) shows web_watch: reading." }
      else { "Harbor does not answer on port 8080 yet. See D:\Guardian\sentinel\logs\server.log; to go back, restore $envFile.bak-$stamp and run restart-server.ps1." })
Say "Done. Log: $log"
