@echo off
title Building Ringtone Studio Portable
cd /d "%~dp0"
REM Builds dist\Ringtone Studio\Ringtone Studio.exe and RingtoneStudio-Portable.zip
REM ---- find Python (works even if it isn't on PATH) ----
set "PYEXE="
set "PYARGS="
if exist ".venv\Scripts\python.exe" set "PYEXE=%CD%\.venv\Scripts\python.exe"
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
"%PYEXE%" %PYARGS% build_portable.py
echo.
if exist "dist\Ringtone Studio" explorer "dist"
pause
