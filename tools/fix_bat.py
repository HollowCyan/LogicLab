"""Generate robust CRLF (Windows) batch launchers for LogicLab."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

FILES = {}

FILES["run.bat"] = r"""@echo off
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

%PY% -m logiclab
if errorlevel 1 (
    echo.
    echo [ERROR] LogicLab failed to start.
    pause
    exit /b 1
)
exit /b 0
"""

FILES["test.bat"] = r"""@echo off
setlocal
cd /d "%~dp0"
set "PYTHONPATH=%~dp0src"

python tests\test_m1.py || goto fail
python tests\test_m2.py || goto fail
python tests\test_m3.py || goto fail
echo.
echo All tests passed.
pause
exit /b 0

:fail
echo.
echo [ERROR] Tests failed.
pause
exit /b 1
"""

FILES["build.bat"] = r"""@echo off
setlocal
cd /d "%~dp0"
if not exist build mkdir build

set "GXX=C:\mingw64\bin\g++.exe"
if not exist "%GXX%" (
    echo [ERROR] g++ not found at %GXX%
    echo Install MinGW-w64 or edit GXX in this file.
    pause
    exit /b 1
)

echo === Building core ===
"%GXX%" -std=c++17 -shared -o build\logiclab_core.dll core\dllmain.cpp -static -static-libgcc -static-libstdc++ -Wl,--out-implib,build\liblogiclab_core.a -I core
if errorlevel 1 (
    echo.
    echo [ERROR] Core build failed.
    pause
    exit /b 1
)
echo Build OK.
echo.
echo === Running tests ===
set "PYTHONPATH=%~dp0src"
python tests\test_m1.py || goto fail
python tests\test_m2.py || goto fail
python tests\test_m3.py || goto fail
echo.
echo === All tests passed ===
echo.
echo === Launching UI ===
python -m logiclab
pause
exit /b 0

:fail
echo.
echo [ERROR] Tests failed.
pause
exit /b 1
"""

FILES["package.bat"] = r"""@echo off
setlocal
cd /d "%~dp0"
if not exist build mkdir build

if not exist build\logiclab_core.dll (
    set "GXX=C:\mingw64\bin\g++.exe"
    if not exist "%GXX%" (
        echo [ERROR] g++ not found at %GXX%
        echo Install MinGW-w64 or build the DLL manually.
        pause
        exit /b 1
    )
    "%GXX%" -std=c++17 -shared -o build\logiclab_core.dll core\dllmain.cpp -static -static-libgcc -static-libstdc++ -Wl,--out-implib,build\liblogiclab_core.a -I core
    if errorlevel 1 (
        echo [ERROR] Core build failed.
        pause
        exit /b 1
    )
)

echo.
echo === Packaging with PyInstaller ===
set "PYTHONPATH=%~dp0src"
python -m PyInstaller --noconfirm --clean --name LogicLab --windowed --add-data "build\logiclab_core.dll;." --paths src src\logiclab\__main__.py
if errorlevel 1 (
    echo [ERROR] Packaging failed.
    pause
    exit /b 1
)
echo.
echo === Done: dist\LogicLab\LogicLab.exe ===
pause
"""

FILES["install.bat"] = r"""@echo off
setlocal
cd /d "%~dp0"

python -m pip install --upgrade pip
if errorlevel 1 goto fail

python -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
if errorlevel 1 goto fail

echo.
echo === Done ===
python -c "import PySide6; print('PySide6', PySide6.__version__)"
python -c "import pytest; print('pytest', pytest.__version__)"
pause
exit /b 0

:fail
echo.
echo [ERROR] Installation failed.
pause
exit /b 1
"""

# Chinese-named convenience launcher (ASCII content, safe for cmd parsing)
FILES["启动LogicLab.bat"] = "@echo off\r\ncall \"%~dp0run.bat\"\r\n"

for name, text in FILES.items():
    # normalize to CRLF exactly once
    body = text.replace("\r\n", "\n").replace("\n", "\r\n")
    if not body.endswith("\r\n"):
        body += "\r\n"
    p = ROOT / name
    p.write_bytes(body.encode("ascii" if name != "启动LogicLab.bat" else "utf-8"))
    print(f"wrote {name}: {len(body)} bytes, crlf={body.count(chr(13)+chr(10))}, lf_only={body.replace(chr(13)+chr(10), '').count(chr(10))}")
