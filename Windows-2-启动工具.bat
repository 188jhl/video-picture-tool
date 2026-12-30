@echo off
rem Switch the console to UTF-8 so Chinese output stays readable.
chcp 65001 >nul
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
rem Always run from the tool folder, wherever it was double-clicked.
cd /d "%~dp0"

rem Prefer the interpreter recorded by the installer, then fall back to PATH.
set PYEXE=
if exist ".env-python.txt" set /p PYEXE=<".env-python.txt"
rem The recorded path may be gone (moved folder / another PC): drop it.
if defined PYEXE if not exist "%PYEXE%" set PYEXE=
if not defined PYEXE set PYEXE=python

rem Fail fast with a clear hint instead of a Python traceback.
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