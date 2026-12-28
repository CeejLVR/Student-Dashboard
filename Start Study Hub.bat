@echo off
rem Double-click this file to open Study Hub. The first run sets everything up (a few minutes).
rem Add the word demo after the file name to open the sample semester instead of your own data.
setlocal
title Study Hub
cd /d "%~dp0"
set "VPY=.venv\Scripts\python.exe"

if exist "%VPY%" goto packages

echo First run: setting up Study Hub. This happens once.
set "PY="
py -3.12 -c "" >nul 2>nul && set "PY=py -3.12"
if not defined PY py -3 -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul && set "PY=py -3"
if not defined PY python -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul && set "PY=python"
if not defined PY goto nopython
%PY% -m venv .venv
if errorlevel 1 goto failed

:packages
rem Install packages only when requirements.txt has changed since the last time.
fc /b requirements.txt .venv\installed-requirements.txt >nul 2>nul
if not errorlevel 1 goto start
echo Installing packages...
"%VPY%" -m pip install --disable-pip-version-check -q -r requirements.txt
if errorlevel 1 goto failed
"%VPY%" -m pip install --disable-pip-version-check -q -r requirements-optional.txt >nul 2>nul
if errorlevel 1 echo Note: an optional extra could not be installed. Everything else works.
copy /y requirements.txt .venv\installed-requirements.txt >nul

:start
echo.
echo Study Hub is opening in your browser. Keep this window open while you use it.
echo Close this window to stop Study Hub.
echo.
if /i "%~1"=="demo" (
  "%VPY%" cli.py serve --demo --open --port 8766
) else (
  "%VPY%" cli.py serve --open
)
if errorlevel 1 goto failed
exit /b 0

:nopython
echo.
echo Python 3.11 or newer was not found.
echo Install Python 3.12 from https://www.python.org/downloads/ and run this again.
pause
exit /b 1

:failed
echo.
echo Study Hub could not start. The message above says why.
pause
exit /b 1
