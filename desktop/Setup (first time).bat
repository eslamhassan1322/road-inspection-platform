@echo off
rem Run this once, before the first start. It needs an internet connection once.
rem After it finishes, the application runs with no network at all.
setlocal
cd /d "%~dp0"
title Road Inspection - first time setup

echo ================================================================
echo   Road Inspection Platform - desktop application, first setup
echo ================================================================
echo.

if exist ".venv\Scripts\python.exe" goto :have_python
if exist "runtime\python\python.exe" goto :have_python

where py >nul 2>nul
if not errorlevel 1 (
  echo Found Python through the "py" launcher. Creating a private environment...
  py -3 -m venv .venv
  goto :have_python
)
where python >nul 2>nul
if not errorlevel 1 (
  echo Found Python on the PATH. Creating a private environment...
  python -m venv .venv
  goto :have_python
)

echo No Python was found, so a private copy is downloaded from python.org.
echo This happens once and needs about 25 MB of internet.
echo.
pause
curl -L -o "%TEMP%\python-3.11.9-amd64.exe" https://www.python.org/ftp/python/3.11.9/python-3.11.9-amd64.exe
if errorlevel 1 goto :failed
"%TEMP%\python-3.11.9-amd64.exe" /quiet InstallAllUsers=0 PrependPath=0 Include_pip=1 Include_tcltk=1 TargetDir="%~dp0runtime\python"
if not exist "runtime\python\python.exe" goto :failed

:have_python
set "PY=%~dp0runtime\python\python.exe"
if exist ".venv\Scripts\python.exe" set "PY=%~dp0.venv\Scripts\python.exe"

echo.
echo Installing the packages the application needs...
"%PY%" -m pip install --upgrade pip
"%PY%" -m pip install -r "requirements-desktop.txt"
if errorlevel 1 goto :failed

echo.
echo Checking that they import...
"%PY%" -c "import cv2, numpy, onnxruntime; print('opencv', cv2.__version__, '/ onnxruntime', onnxruntime.__version__)"
if errorlevel 1 goto :failed

echo.
echo Setup finished. Start the application with "Start Road Inspection.bat".
pause
exit /b 0

:failed
echo.
echo Setup did not finish. The message above says why.
echo If pip could not reach the internet, connect once and run this again.
pause
exit /b 1
