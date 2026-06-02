@echo off
setlocal enabledelayedexpansion

rem Windows launcher for unifi-free-ip.
rem - Creates/uses a local venv in .venv
rem - Installs the project (editable) into that venv
rem - Runs the CLI (defaults to: allocate)

cd /d "%~dp0"

set "EXIT_CODE=0"

if not exist ".venv\Scripts\python.exe" (
  echo Creating venv in .venv...
  py -3 -m venv ".venv"
  if errorlevel 1 (
    echo Failed to create venv. Ensure Python 3.10+ is installed.
    set "EXIT_CODE=1"
    goto :end
  )
)

set "PY=.venv\Scripts\python.exe"

echo Installing dependencies (editable)...
"%PY%" -m pip install -U pip >nul
"%PY%" -m pip install -e .
if errorlevel 1 (
  echo pip install failed.
  set "EXIT_CODE=1"
  goto :end
)

if "%~1"=="" (
  "%PY%" -m unifi_free_ip allocate
) else (
  "%PY%" -m unifi_free_ip %*
)

:end
if not "%EXIT_CODE%"=="0" (
  echo.
  echo Exited with code %EXIT_CODE%.
)
echo.
pause
exit /b %EXIT_CODE%

