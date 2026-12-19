@echo off
setlocal
cd /d "%~dp0"
set "PYTHONPATH=%~dp0src"
set "QT_QPA_PLATFORM=offscreen"

echo === pytest ===
python -m pytest -q || goto fail

echo.
echo === LogicLab selftest ===
python -m logiclab --selftest || goto fail

echo.
echo All checks passed.
pause
exit /b 0

:fail
echo.
echo [ERROR] Checks failed.
pause
exit /b 1
