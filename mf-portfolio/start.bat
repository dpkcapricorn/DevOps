@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" launch.py
) else (
    py -3.12 -V >nul 2>&1
    if errorlevel 1 (
        python launch.py
    ) else (
        py -3.12 launch.py
    )
)
if errorlevel 1 (
    echo Setup or startup failed. Check the message above and the README.
    pause
    exit /b 1
)
