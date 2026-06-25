@echo off
setlocal
cd /d "%~dp0.."

echo ==========================================
echo StoryCraft Backend Server
echo ==========================================

echo [INFO] URL:  http://localhost:8000
echo [INFO] Docs: http://localhost:8000/docs
echo.

if not exist ".venv\Scripts\python.exe" (
  echo [ERROR] .venv\Scripts\python.exe not found.
  exit /b 1
)

set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
set HF_HUB_OFFLINE=1
".venv\Scripts\python.exe" -m uvicorn main:app --host 0.0.0.0 --port 8000 --reload
exit /b %ERRORLEVEL%
