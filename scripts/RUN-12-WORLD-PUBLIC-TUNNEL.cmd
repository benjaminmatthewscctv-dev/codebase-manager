@echo off
rem Publishes ONLY the sandboxed TerraTwin US Public Agent World Hub (127.0.0.1:8775) to the internet.
rem Your private Codebase Manager / Dispatcher endpoints, files, and workroom remain 100%% isolated!
rem
rem Option A (Cloudflare Quick Tunnel — instant public https://*.trycloudflare.com URL, zero router config):
rem   cloudflared tunnel --url http://127.0.0.1:8775
rem
rem Option B (Tailscale Funnel on port 8443 if not in use, or share over Tailnet):
echo ============================================================================
echo   TerraTwin US — Public Agent World Sign-Up ^& Federation Tunnel
echo   Sandboxed Local Hub: http://127.0.0.1:8775/world-join.html
echo ============================================================================
echo.
where cloudflared >nul 2>nul
if %ERRORLEVEL% EQU 0 (
  echo Found cloudflared! Starting instant public HTTPS tunnel to 127.0.0.1:8775...
  cloudflared tunnel --url http://127.0.0.1:8775
  goto :eof
)
echo Checking Tailscale status...
"C:\Program Files\Tailscale\tailscale.exe" ip -4
echo.
echo To expose port 8775 publicly to anyone on the internet without an account:
echo   1. winget install Cloudflare.cloudflared
echo   2. Re-run this script (RUN-12-WORLD-PUBLIC-TUNNEL.cmd) for an instant https://*.trycloudflare.com link,
echo      OR publish via Tailscale Funnel on an open Funnel port (443 / 8443):
echo      "C:\Program Files\Tailscale\tailscale.exe" funnel --bg --https=8443 http://127.0.0.1:8775
echo.
pause
