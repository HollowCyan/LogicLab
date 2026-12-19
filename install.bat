@echo off
setlocal
cd /d "%~dp0"

echo === LogicLab 开发环境安装 ===
python -m pip install --upgrade pip
if errorlevel 1 goto fail

python -m pip install -e ".[dev]" -i https://pypi.tuna.tsinghua.edu.cn/simple
if errorlevel 1 goto fail

echo.
echo === 构建仿真内核 ===
if exist "tools\build_core.ps1" (
    powershell -NoProfile -ExecutionPolicy Bypass -File "tools\build_core.ps1"
) else (
    echo [WARN] tools\build_core.ps1 not found; please build build\logiclab_core.dll manually.
)
if errorlevel 1 goto fail

echo.
echo === Done ===
python -c "import PySide6; print('PySide6', PySide6.__version__)"
python -c "import logiclab; print('LogicLab', logiclab.__version__)"
pause
exit /b 0

:fail
echo.
echo [ERROR] Installation failed.
pause
exit /b 1
