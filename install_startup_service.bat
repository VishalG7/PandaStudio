@echo off
setlocal
cd /d "%~dp0"

echo ============================================================
echo   Panda Studio - Install Background Startup Service
echo ============================================================

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$dir = (Resolve-Path '%~dp0').Path; " ^
  "$pyw = (Get-Command pythonw.exe -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty Source); " ^
  "if ($pyw) { $exe = $pyw; $arg = '\"' + (Join-Path $dir 'server.py') + '\" --no-browser'; } " ^
  "elseif (Test-Path (Join-Path $dir 'dist\PandaStudio.exe')) { $exe = (Join-Path $dir 'dist\PandaStudio.exe'); $arg = '--no-browser'; } " ^
  "else { Write-Error 'Neither pythonw.exe nor dist\PandaStudio.exe was found.'; exit 1; } " ^
  "$action = New-ScheduledTaskAction -Execute $exe -Argument $arg -WorkingDirectory $dir; " ^
  "$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME; " ^
  "$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew; " ^
  "$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited; " ^
  "Register-ScheduledTask -TaskName 'PandaStudioService' -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Description 'Runs Panda Studio local server silently in the background at user logon.' -Force | Out-Null; " ^
  "Write-Host ('Registered PandaStudioService using: ' + $exe);"

if %ERRORLEVEL% NEQ 0 (
    echo Failed to register startup service.
    pause
    exit /b 1
)

echo Starting PandaStudioService now...
schtasks /Run /TN "PandaStudioService" >nul 2>&1

echo.
echo Done! Panda Studio will now start silently at Windows login.
echo URL: http://localhost:6700
echo To remove it anytime, run uninstall_startup_service.bat.
pause
