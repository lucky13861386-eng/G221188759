@echo off
setlocal EnableExtensions
chcp 65001 >nul
title XiaBao update
set "XB=%USERPROFILE%\XiaBao"
if exist "%~dp0tools\shopee-video-maker\app.py" set "XB=%~dp0"
cd /d "%XB%"
echo ==================================================
echo   XiaBao update (about 1 minute)
echo ==================================================
where git >nul 2>nul
if errorlevel 1 (
  echo Git not found. Please tell Claude: "git not found".
  pause
  exit /b 1
)
git pull --ff-only origin main
git pull --no-edit origin feat/android-app 2>nul
set PYTHONUTF8=1
set "PYEXE=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not exist "%PYEXE%" for /f "delims=" %%i in ('py -3.12 -c "import sys;print(sys.executable)" 2^>nul') do set "PYEXE=%%i"
powershell -NoProfile -Command "Get-CimInstance Win32_Process -Filter \"Name='python.exe' or Name='pythonw.exe'\" | Where-Object { $_.CommandLine -like '*shopee-video-maker*app.py*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }" >nul 2>nul
"%PYEXE%" "tools\shopee-video-maker\setup_app.py" --autostart
echo.
echo Done. XiaBao now runs in the background and starts with Windows.
echo Open the XiaBao app on your phone (same Wi-Fi).
pause
