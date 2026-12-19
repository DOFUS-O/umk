@echo off
REM ============================================================
REM  UMK demo launcher (ASCII only - do not add Cyrillic here!)
REM  Russian messages come from installer.py
REM  Needs Python 3.10+ installed with "Add python.exe to PATH"
REM ============================================================
chcp 65001 >nul 2>&1
cd /d "%~dp0"
set "P=python"
%P% --version >nul 2>&1
if errorlevel 1 set "P=py -3"
%P% installer.py %*
if errorlevel 1 pause
