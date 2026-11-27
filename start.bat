@echo off
REM ──────────────────────────────────────────────
REM  TrackWasher — Start (Windows CMD)
REM ──────────────────────────────────────────────

REM Find the venv interpreter (handle both Scripts and bin layouts)
set "VPY=%~dp0.venv\Scripts\python.exe"
if not exist "%VPY%" set "VPY=%~dp0.venv\bin\python.exe"

REM The venv is usable only if its interpreter still runs and streamlit imports.
REM The folder can outlive the Python it was built from, so its presence is not enough.
"%VPY%" -c "import streamlit" >nul 2>&1
if errorlevel 1 (
    echo.
    echo   Virtual environment missing or broken. Running install.bat...
    call "%~dp0install.bat"
)

set "VPY=%~dp0.venv\Scripts\python.exe"
if not exist "%VPY%" set "VPY=%~dp0.venv\bin\python.exe"
"%VPY%" -c "import streamlit" >nul 2>&1
if errorlevel 1 (
    echo   [ERROR] The virtual environment still does not work. See the messages above.
    pause
    exit /b 1
)

echo.
echo   TrackWasher — Starting Streamlit UI...
echo   ─────────────────────────────────────────
echo.

REM "python -m streamlit" always runs with the venv interpreter.
"%VPY%" -m streamlit run "%~dp0trackwasher.py" --server.headless=false
