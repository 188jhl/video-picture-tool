@echo off
rem Legacy alias kept for old habits.
rem Same logic as the labelled Windows launcher; keep this file ASCII-only.
chcp 65001 >nul
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"

rem Same lookup as Windows-2: recorded interpreter first, then PATH.
set PYEXE=
if exist ".env-python.txt" set /p PYEXE=<".env-python.txt"
if defined PYEXE if not exist "%PYEXE%" set PYEXE=
if not defined PYEXE set PYEXE=python

rem Import check catches a missing dependency before the server starts.
"%PYEXE%" -c "import fastapi, uvicorn, yt_dlp, playwright" >nul 2>nul
if errorlevel 1 (
    echo.
    echo [ERROR] Environment is not ready.
    echo         Please double-click the install file first: Windows-1-... .bat
    echo.
    pause
    exit /b 1
)

echo.
"%PYEXE%" app.py
echo.
pause