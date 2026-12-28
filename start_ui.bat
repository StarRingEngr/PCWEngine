@echo off
setlocal
cd /d "%~dp0"

rem One-click launcher for the PCWEngine first-flight 3D demo.
rem Builds release pcw-headless when needed, then runs: py -m pcw_ui [args]
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\run_ui.ps1" %*
if errorlevel 1 (
    echo.
    echo [start_ui] Launcher failed. See messages above.
    if "%~1"=="" pause
)
endlocal
