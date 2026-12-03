@echo off
chcp 65001 >nul
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    set "PY_BIN=.venv\Scripts\python.exe"
) else (
    set "PY_BIN=python"
)
echo [living-pet] Starting Web Management Console at http://127.0.0.1:13120/ ...
"%PY_BIN%" "%~dp0scripts\start.py" --open
if errorlevel 1 (
    echo.
    echo [ERROR] Failed to start console. Make sure Python 3.10+ and aiohttp are installed.
    pause
)
