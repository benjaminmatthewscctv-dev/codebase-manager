@echo off
echo Enrolling your phone's fingerprint key on this PC.
echo First, in the Dispatch app: Fingerprint key, then Set up. Keep the number it shows in front of you.
echo Approve the Windows prompt that follows, then type that number in the window that opens.
powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process cmd -Verb RunAs -ArgumentList '/k C:\Python314\python.exe -I C:\ProgramData\CbmElevate\helper.py enrol D:\salavage\codebase-manager\data\elevate\pending_key.json'"
