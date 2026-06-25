@echo off
setlocal
cd /d "%~dp0.."

if not exist ".venv\Scripts\python.exe" (
  echo [ERROR] .venv\Scripts\python.exe not found
  exit /b 1
)

.venv\Scripts\python.exe scripts\run_outline_contract_tests.py
exit /b %ERRORLEVEL%
