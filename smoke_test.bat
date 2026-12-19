@echo off
REM Acceptance smoke test: 34 checks. ASCII only.
chcp 65001 >nul 2>&1
cd /d "%~dp0"
set "P=python"
%P% --version >nul 2>&1
if errorlevel 1 set "P=py -3"
%P% installer.py --smoke
if errorlevel 1 pause
