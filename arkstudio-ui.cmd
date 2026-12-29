@echo off
setlocal
set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"
set "PY=%ROOT%\python\python.exe"
if not exist "%PY%" set "PY=%ROOT%\ark-battle\.venv\Scripts\python.exe"
if not exist "%PY%" (
    call "%ROOT%\ark-battle\start_windows.bat"
    exit /b %errorlevel%
)
set "PYTHONPATH=%ROOT%\ark-battle\tools;%ROOT%\ark-battle\src"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
echo [ArkStudio] Starting server on http://127.0.0.1:8766 ...
"%PY%" -m map_editor.server --host 127.0.0.1 --port 8766 --open-browser
pause
