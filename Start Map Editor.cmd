@echo off
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (
  py serve.py --open
) else (
  python serve.py --open
)
if errorlevel 1 pause
