@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem Use the built-in Windows PowerShell by absolute path; PATH may be altered.
set "PS1=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if not exist "%PS1%" set "PS1=powershell"
rem Read-only checks plus one trial start; writes a report txt next to the tool.
"%PS1%" -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\diagnose.ps1"