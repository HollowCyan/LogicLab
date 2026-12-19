@echo off
setlocal
cd /d "%~dp0"

set "PYTHONPATH=%~dp0src"
set "PY="
where python >nul 2>nul
if not errorlevel 1 set "PY=python"
if not defined PY (
    where py >nul 2>nul
    if not errorlevel 1 set "PY=py -3"
)
if not defined PY (
    echo [ERROR] Python 3 not found. Install Python 3.10+ and add it to PATH.
    echo Download: https://www.python.org/downloads/
    pause
    exit /b 1
)

%PY% -m logiclab %*
if errorlevel 1 (
    echo.
    echo [ERROR] LogicLab failed to start. See %%APPDATA%%\LogicLab\logs\logiclab.log
    pause
    exit /b 1
)
exit /b 0
