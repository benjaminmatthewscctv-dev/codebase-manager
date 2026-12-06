@echo off
echo Installing the Dispatcher's elevation helper: admin commands approved by fingerprint on your phone.
echo Approve the Windows prompt that follows. This is the one time it is needed.
powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process powershell -Verb RunAs -ArgumentList '-NoExit -NoProfile -ExecutionPolicy Bypass -File \"D:\_migration\8-install-dispatch-elevation.ps1\"'"
