@echo off
setlocal EnableExtensions
cd /d "%~dp0"
chcp 65001 >nul
title XiaBao APP - keep this window open while using the app
set PYTHONUTF8=1
set "PYEXE=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if exist "%PYEXE%" goto run
set "PYEXE="
for /f "delims=" %%i in ('py -3.12 -c "import sys;print(sys.executable)" 2^>nul') do set "PYEXE=%%i"
if defined PYEXE if exist "%PYEXE%" goto run
echo Python not found. Please run the setup file first.
pause
exit /b 1

:run
"%PYEXE%" "tools\shopee-video-maker\app.py" --open-qr
echo.
echo The app has stopped.
pause
