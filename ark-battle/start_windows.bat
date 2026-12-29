@echo off
setlocal enabledelayedexpansion
set "ARK_ROOT=%~dp0"
if "%ARK_ROOT:~-1%"=="\" set "ARK_ROOT=%ARK_ROOT:~0,-1%"
set "PORTABLE_PY=%ARK_ROOT%\..\python\python.exe"
set "VENV_PY=%ARK_ROOT%\.venv\Scripts\python.exe"
if exist "%PORTABLE_PY%" (
    set "RUN_PY=%PORTABLE_PY%"
) else (
    set "RUN_PY=%VENV_PY%"
    if not exist "%VENV_PY%" (
        where python >nul 2>&1
        if errorlevel 1 (
            echo [ERROR] Python 3.11+ not found. Download the Windows Portable ZIP or install Python 3.11+.
            pause
            exit /b 1
        )
        echo [1/2] Creating local Python venv...
        python -m venv "%ARK_ROOT%\.venv"
        if errorlevel 1 (
            echo [ERROR] Failed to create virtual environment.
            pause
            exit /b 1
        )
        echo [2/2] Installing dependencies...
        "%VENV_PY%" -m pip install --upgrade pip -q
        "%VENV_PY%" -m pip install -e "%ARK_ROOT%"
        if errorlevel 1 (
            echo [ERROR] Dependency installation failed.
            pause
            exit /b 1
        )
    )
)
set "PYTHONPATH=%ARK_ROOT%\tools;%ARK_ROOT%\src"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
echo [ArkStudio] Starting server on http://127.0.0.1:8766 ...
"%RUN_PY%" -m map_editor.server --host 127.0.0.1 --port 8766 --open-browser
pause
