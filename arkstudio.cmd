@echo off
setlocal
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "PYTHONPATH=%~dp0ark-battle\tools;%~dp0ark-battle\src;%PYTHONPATH%"
if exist "%~dp0python\python.exe" (
    "%~dp0python\python.exe" -m arkbattle.cli %*
) else if exist "%~dp0ark-battle\.venv\Scripts\python.exe" (
    "%~dp0ark-battle\.venv\Scripts\python.exe" -m arkbattle.cli %*
) else (
    python -m arkbattle.cli %*
)
exit /b %errorlevel%
