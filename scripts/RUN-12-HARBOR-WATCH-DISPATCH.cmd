@echo off
rem Lets Harbor's Sentry read what the Codebase Manager's phone listeners refuse (the public Funnel address too).
rem   Adds one line to D:\Guardian\sentinel\server.env (a copy is kept) and restarts the Harbor server.
rem   Harbor also answers DNS for the home, so lookups pause for a few seconds while it restarts.
rem   What it does, line by line, and how to undo it: D:\_migration\12-harbor-watch-dispatch.ps1
echo Harbor will be told to watch the dispatcher's phone listeners, then restarted (approve the UAC prompt)...
powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process powershell -Verb RunAs -ArgumentList '-NoExit -NoProfile -ExecutionPolicy Bypass -File \"D:\_migration\12-harbor-watch-dispatch.ps1\"'"
