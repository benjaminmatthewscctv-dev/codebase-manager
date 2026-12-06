#Requires -RunAsAdministrator
# Lets a paired phone reach the Codebase Manager's dispatcher on your home network, and nothing else.
#   Adds ONE inbound Windows Firewall rule: TCP 8768, only on networks Windows has marked Private, and only from
#   addresses on that same network (LocalSubnet). On a public network (a cafe, a hotel) the port stays closed.
#   The listener is encrypted with the PC's own certificate, which the Dispatch app insists on, and the manager
#   still refuses every request that does not carry a paired device's token.
# To undo:  Remove-NetFirewallRule -DisplayName 'Codebase Manager (home network, phones)'
$ErrorActionPreference = 'Stop'
$stamp = Get-Date -Format yyyyMMdd-HHmm
$log = "D:\_migration\dispatch-lan-firewall-$stamp.log"
function Say($m){ $m | Out-String -Width 200 | ForEach-Object { $_.TrimEnd() } | Tee-Object $log -Append }
$name = 'Codebase Manager (home network, phones)'
Say "=== dispatch home-network firewall rule, $(Get-Date) ==="
$old = Get-NetFirewallRule -DisplayName $name -ErrorAction SilentlyContinue
if ($old) { Say "Rule already exists; replacing it."; $old | Remove-NetFirewallRule }
New-NetFirewallRule -DisplayName $name -Direction Inbound -Action Allow -Protocol TCP -LocalPort 8768 `
  -RemoteAddress LocalSubnet -Profile Private `
  -Description 'Paired phones reach the dispatcher over the home network (HTTPS, pinned certificate). Created by D:\_migration\10-dispatch-lan-firewall.ps1' | Out-Null
Get-NetFirewallRule -DisplayName $name | Get-NetFirewallAddressFilter | ForEach-Object { Say "  remote addresses allowed: $($_.RemoteAddress)" }
Get-NetFirewallRule -DisplayName $name | Get-NetFirewallPortFilter | ForEach-Object { Say "  local port: $($_.LocalPort)/$($_.Protocol)" }
Say "  networks this PC is on now, and how Windows has marked them:"
Get-NetConnectionProfile | ForEach-Object { Say "    $($_.Name) on $($_.InterfaceAlias): $($_.NetworkCategory)" }
$public = Get-NetConnectionProfile | Where-Object { $_.NetworkCategory -eq 'Public' -and $_.InterfaceAlias -notmatch 'Tailscale|vEthernet|WSL' }
if ($public) {
    Say ""
    Say "NOTE: $(@($public).Count) network(s) above are marked Public, so the rule does not open the port there."
    Say "If one of them is your home network, mark it Private: Settings > Network & internet > (the network) > Private network."
    Say "This script does not change that for you."
}
Say "Done. Log: $log"
