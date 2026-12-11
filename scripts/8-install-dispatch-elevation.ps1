# Installs the Dispatcher's elevation helper. Run through RUN-8-INSTALL-DISPATCH-ELEVATION.cmd (it asks for
# administrator rights once). After this, an administrator command asked for by the Dispatcher runs only when it
# carries the signature of a fingerprint key enrolled on this PC (see RUN-9), so this adds no way for any other
# program to get administrator rights.
#
# What it does:
#   1. makes C:\ProgramData\CbmElevate, writable by administrators only
#   2. copies the helper (two Python files) there from the Codebase Manager
#   3. registers a task "Dispatch Elevation Helper" that starts it, elevated, when you log on
#   4. starts it and checks that it answers
# To remove it again:  Unregister-ScheduledTask -TaskName 'Dispatch Elevation Helper' -Confirm:$false
#                      Remove-Item C:\ProgramData\CbmElevate -Recurse -Force
$ErrorActionPreference = 'Stop'
$stamp = Get-Date -Format 'yyyyMMdd-HHmm'
Start-Transcript -Path "D:\_migration\dispatch-elevation-$stamp.log" | Out-Null
try {
    $source  = 'D:\salavage\codebase-manager\cbm'
    $target  = 'C:\ProgramData\CbmElevate'
    $python  = 'C:\Python314\python.exe'
    $pythonw = 'C:\Python314\pythonw.exe'
    $task    = 'Dispatch Elevation Helper'

    $me = [Security.Principal.WindowsIdentity]::GetCurrent()
    if (-not ([Security.Principal.WindowsPrincipal]$me).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        throw 'This has to run with administrator rights. Start it with RUN-8-INSTALL-DISPATCH-ELEVATION.cmd.'
    }
    foreach ($f in @($python, $pythonw, "$source\elevate_helper.py", "$source\p256.py")) {
        if (-not (Test-Path $f)) { throw "Missing: $f" }
    }

    # The helper runs elevated, so nothing it loads may be changeable without administrator rights.
    $loose = icacls 'C:\Python314' | Select-String -Pattern '(Users|Authenticated Users|Everyone|INTERACTIVE):.*\((F|M|W|IO\)\(M|IO\)\(F)'
    if ($loose) {
        throw "C:\Python314 can be changed without administrator rights ($($loose.Line.Trim())). The helper would not be safe; nothing was installed."
    }

    Write-Host "1. Folder $target (administrators only can write)"
    New-Item -ItemType Directory -Force -Path $target | Out-Null
    icacls $target /inheritance:r /grant:r '*S-1-5-32-544:(OI)(CI)F' '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-545:(OI)(CI)RX' | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Could not set the permissions of the folder.' }

    Write-Host '2. Copying the helper'
    $running = Get-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue
    if ($running) { Stop-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue; Start-Sleep -Seconds 1 }
    Copy-Item "$source\elevate_helper.py" "$target\helper.py" -Force
    Copy-Item "$source\p256.py" "$target\p256.py" -Force
    Get-FileHash "$target\helper.py", "$target\p256.py" -Algorithm SHA256 | ForEach-Object { Write-Host "   $($_.Hash.Substring(0,16))  $($_.Path)" }

    Write-Host "3. Task '$task' (starts elevated when $($me.Name) logs on)"
    $action    = New-ScheduledTaskAction -Execute $pythonw -Argument "-I `"$target\helper.py`" serve" -WorkingDirectory $target
    $trigger   = New-ScheduledTaskTrigger -AtLogOn -User $me.Name
    $principal = New-ScheduledTaskPrincipal -UserId $me.Name -LogonType Interactive -RunLevel Highest
    $settings  = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) `
                     -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew
    Register-ScheduledTask -TaskName $task -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force `
        -Description 'Runs an administrator command for the Codebase Manager Dispatcher only when it is signed by an enrolled fingerprint key.' | Out-Null

    Write-Host '4. Starting it'
    Start-ScheduledTask -TaskName $task
    $answer = $null
    foreach ($try in 1..10) {
        Start-Sleep -Milliseconds 700
        try {
            $c = New-Object Net.Sockets.TcpClient('127.0.0.1', 8767)
            $s = $c.GetStream(); $w = New-Object IO.StreamWriter($s); $r = New-Object IO.StreamReader($s)
            $w.WriteLine('{"op":"ping"}'); $w.Flush()
            $answer = $r.ReadLine() | ConvertFrom-Json
            $c.Close()
            break
        } catch { }
    }
    if (-not $answer) { throw 'The helper was installed but does not answer on port 8767. See the log in C:\ProgramData\CbmElevate.' }
    Write-Host ''
    Write-Host "Installed. The helper is running, elevated: $($answer.elevated). Fingerprint keys enrolled: $(@($answer.keys).Count)."
    if (@($answer.keys).Count -eq 0) {
        Write-Host 'Next: in the Dispatch app open Fingerprint key and choose Set up, then run'
        Write-Host '      D:\_migration\RUN-9-ENROL-FINGERPRINT-KEY.cmd  and type the number the phone shows.'
    }
} catch {
    Write-Host ''
    Write-Host "NOT INSTALLED: $($_.Exception.Message)" -ForegroundColor Red
} finally {
    Stop-Transcript | Out-Null
}
