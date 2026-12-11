@echo off
rem Publishes the Codebase Manager's dispatcher on the internet through Tailscale Funnel.
rem   Public address:  https://<this PC's Tailscale name>:10000   (encrypted up to this PC)
rem   It forwards to a listener that answers on this PC only (127.0.0.1:8769) and refuses every request that
rem   does not carry a paired device's token. Admin commands still need your fingerprint.
rem   The two addresses Tailscale already serves from this PC (ports 443 and 8443) are not touched.
rem To switch it off again:
rem   "C:\Program Files\Tailscale\tailscale.exe" funnel --https=10000 off
echo Publishing the dispatcher through Tailscale Funnel on port 10000...
echo.
"C:\Program Files\Tailscale\tailscale.exe" funnel --bg --https=10000 http://127.0.0.1:8769
echo.
echo ---- what Tailscale serves from this PC now ----
"C:\Program Files\Tailscale\tailscale.exe" funnel status
echo.
echo If Tailscale printed a link above, open it: Funnel has to be allowed for this PC in your Tailscale admin page,
echo then run this again. To switch the public address off:
echo   "C:\Program Files\Tailscale\tailscale.exe" funnel --https=10000 off
echo.
pause
