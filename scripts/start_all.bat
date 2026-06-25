@echo off
setlocal
cd /d "%~dp0.."

echo ==========================================
echo StoryCraft Start All (Unified Entry)
echo ==========================================
echo [INFO] This script delegates to start_all.py.
echo.

if not exist ".venv\Scripts\python.exe" (
  echo [ERROR] .venv\Scripts\python.exe not found.
  echo [HINT] Create the virtual environment first.
  exit /b 1
)

".venv\Scripts\python.exe" scripts\start_all.py
exit /b %ERRORLEVEL%
