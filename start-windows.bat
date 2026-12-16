@echo off
title Ringtone Studio
cd /d "%~dp0"
REM Needs Python 3.10+ and FFmpeg (winget install Gyan.FFmpeg)
REM ---- find Python (works even if it isn't on PATH) ----
set "PYEXE="
set "PYARGS="
if not defined PYEXE py -3 -c "import sys" >nul 2>nul && set "PYEXE=py" && set "PYARGS=-3"
if not defined PYEXE python -c "import sys" >nul 2>nul && set "PYEXE=python"
if not defined PYEXE for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do if exist "%%D\python.exe" set "PYEXE=%%D\python.exe"
if not defined PYEXE for /d %%D in ("%ProgramFiles%\Python3*") do if exist "%%D\python.exe" set "PYEXE=%%D\python.exe"
if not defined PYEXE for /d %%D in ("C:\Python3*") do if exist "%%D\python.exe" set "PYEXE=%%D\python.exe"
if not defined PYEXE (
  echo.
  echo  Python was not found on this PC.
  echo  Install it from https://www.python.org/downloads/
  echo  and tick "Add python.exe to PATH" on the first screen, then run this again.
  echo.
  pause
  exit /b 1
)
echo Using Python: %PYEXE% %PYARGS%
if not exist .venv ( "%PYEXE%" %PYARGS% -m venv .venv )
call .venv\Scripts\activate
pip install -r requirements.txt
echo.
echo Open http://localhost:8000 on this PC, or http://YOUR-PC-IP:8000 on your phone (same Wi-Fi)
uvicorn app:app --host 0.0.0.0 --port 8000
pause
