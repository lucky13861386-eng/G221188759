@echo off
setlocal EnableExtensions
cd /d "%~dp0"
chcp 65001 >nul
title XiaBao APP Setup
echo ==================================================
echo   XiaBao APP setup  (first time: 10-20 minutes)
echo   Please keep this window open until it says done.
echo ==================================================
echo.
set "PYEXE=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if exist "%PYEXE%" goto run

echo [1/2] Installing Python 3.12 ...
where winget >nul 2>nul
if errorlevel 1 goto trypy
winget install -e --id Python.Python.3.12 --scope user --accept-source-agreements --accept-package-agreements
if exist "%PYEXE%" goto run

:trypy
set "PYEXE="
for /f "delims=" %%i in ('py -3.12 -c "import sys;print(sys.executable)" 2^>nul') do set "PYEXE=%%i"
if defined PYEXE if exist "%PYEXE%" goto run
echo.
echo Could not install Python automatically.
echo Please install Python 3.12 from the page that opens now.
echo Tick "Add python.exe to PATH", then double-click this file again.
start "" "https://www.python.org/downloads/release/python-3128/"
pause
exit /b 1

:run
echo [2/2] Installing XiaBao APP with "%PYEXE%" ...
set PYTHONUTF8=1
"%PYEXE%" -m pip install --upgrade pip --quiet --disable-pip-version-check
"%PYEXE%" "tools\shopee-video-maker\setup_app.py"
echo.
echo Done. You can close this window.
pause
