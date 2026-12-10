@echo off
setlocal
cd /d "%~dp0"

echo ============================================================
echo   Panda Studio - Uninstall Background Startup Service
echo ============================================================

schtasks /End /TN "PandaStudioService" >nul 2>&1
schtasks /Delete /TN "PandaStudioService" /F

if %ERRORLEVEL% EQU 0 (
    echo PandaStudioService removed from Windows startup.
) else (
    echo PandaStudioService was not found or could not be removed.
)
pause
