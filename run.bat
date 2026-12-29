@echo off
setlocal
cd /d "%~dp0" || exit /b 1
where py >nul 2>nul
if errorlevel 1 (
    python scripts\launch.py
) else (
    py -3 scripts\launch.py
)
exit /b %errorlevel%
