@echo off
echo ============================================================
echo StoryCraft Virtual Environment Rebuild
echo ============================================================
echo.
echo This script will:
echo 1. Delete old virtual environment
echo 2. Create new virtual environment
echo 3. Upgrade pip/setuptools/wheel
echo 4. Install all dependencies
echo.
pause

cd /d "%~dp0.."

echo.
echo [1/4] Deleting old virtual environment...
if exist .venv (
    rmdir /s /q .venv
    echo   OK - Old environment deleted
) else (
    echo   OK - No old environment
)

echo.
echo [2/4] Creating new virtual environment...
python -m venv .venv
if %ERRORLEVEL% NEQ 0 (
    echo   ERROR - Failed to create environment
    pause
    exit /b 1
)
echo   OK - New environment created

echo.
echo [3/4] Upgrading base tools...
.venv\Scripts\python.exe -m pip install --upgrade pip setuptools wheel
if %ERRORLEVEL% NEQ 0 (
    echo   ERROR - Failed to upgrade tools
    pause
    exit /b 1
)
echo   OK - Base tools upgraded

echo.
echo [4/4] Installing dependencies...
.venv\Scripts\pip.exe install -r requirements.txt
if %ERRORLEVEL% NEQ 0 (
    echo   ERROR - Failed to install dependencies
    pause
    exit /b 1
)
echo   OK - Dependencies installed

echo.
echo ============================================================
echo SUCCESS - Virtual environment rebuilt!
echo ============================================================
echo.
echo Now you can run:
echo   start_backend.bat
echo.
pause
