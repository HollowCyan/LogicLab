@echo off
setlocal
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "tools\build_release.ps1" -Clean
if errorlevel 1 (
    echo.
    echo [ERROR] Release build failed.
    pause
    exit /b 1
)
pause
exit /b 0
