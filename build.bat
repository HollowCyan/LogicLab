@echo off
setlocal
cd /d "%~dp0"

if exist "tools\build_core.ps1" (
    powershell -NoProfile -ExecutionPolicy Bypass -File "tools\build_core.ps1"
) else (
    echo [ERROR] tools\build_core.ps1 not found. Cannot build the simulation core.
    pause
    exit /b 1
)
if errorlevel 1 (
    echo.
    echo [ERROR] Core build failed.
    pause
    exit /b 1
)

set "PYTHONPATH=%~dp0src"
echo.
echo === Running tests ===
set "QT_QPA_PLATFORM=offscreen"
python -m pytest -q
set "QT_QPA_PLATFORM="
if errorlevel 1 (
    echo.
    echo [ERROR] Tests failed.
    pause
    exit /b 1
)

echo.
echo === Launching LogicLab ===
python -m logiclab
if errorlevel 1 (
    echo.
    echo [ERROR] LogicLab failed to start.
    pause
    exit /b 1
)
exit /b 0
