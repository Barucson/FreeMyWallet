@echo off
rem FreeMyWallet launcher for Windows.
rem Creates .venv on first run, installs requirements, starts the server
rem on http://127.0.0.1:8000 and opens the browser.
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Creating virtual environment in .venv ...
    where py >nul 2>nul
    if not errorlevel 1 (
        py -3 -m venv .venv
    ) else (
        python -m venv .venv
    )
    if not exist ".venv\Scripts\python.exe" (
        echo.
        echo Could not create the virtual environment.
        echo Install Python 3.11 or newer from https://www.python.org/downloads/ and try again.
        pause
        exit /b 1
    )
)

".venv\Scripts\python.exe" -c "import sys; sys.exit(sys.version_info < (3, 11))"
if errorlevel 1 (
    echo FreeMyWallet needs Python 3.11 or newer. Delete the .venv folder after upgrading Python.
    pause
    exit /b 1
)

echo Checking dependencies ...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt
if errorlevel 1 (
    echo.
    echo Could not install the dependencies. Check your internet connection and try again.
    pause
    exit /b 1
)

".venv\Scripts\python.exe" -m freemywallet %*
if errorlevel 1 pause
