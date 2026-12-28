@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PS1=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if not exist "%PS1%" set "PS1=powershell"
"%PS1%" -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\install-win.ps1"
