@echo off
rem Turns on Sentry's port-scan watch and lets the Dispatch app's Security page show and manage Harbor's Sentry.
rem   1. Windows Firewall starts logging the packets it drops (nothing is opened or closed).
rem   2. D:\Guardian\sentinel\server.env gains the lines that name the manager's attack log and the shared folder,
rem      if they are not there yet (a copy is kept), and the Harbor server is restarted.
rem      Harbor also answers DNS for the home, so lookups pause for a few seconds while it restarts.
rem   What it does, line by line, and how to undo it: D:\_migration\14-harbor-sentry-switch.ps1
echo Port-scan logging goes on and Harbor is linked to the Security page, then restarted (approve the UAC prompt)...
powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process powershell -Verb RunAs -ArgumentList '-NoExit -NoProfile -ExecutionPolicy Bypass -File \"D:\_migration\14-harbor-sentry-switch.ps1\" -PortScan on -Link'"
