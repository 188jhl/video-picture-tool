@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem Use the built-in Windows PowerShell by absolute path; PATH may be altered.
set "PS1=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if not exist "%PS1%" set "PS1=powershell"
rem Bypass applies to this run only; the machine policy is left unchanged.
"%PS1%" -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\install-win.ps1"
