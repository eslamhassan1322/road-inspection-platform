@echo off
rem Build a single .exe for Windows, so the demo laptop needs nothing installed.
rem
rem This has to run ON Windows: PyInstaller cannot cross-compile from Linux.
rem It was therefore NOT run while building this folder, and the result is
rem unverified - run it once at home, before the demo, not on the morning of it.
setlocal
cd /d "%~dp0"
title Build the Windows executable

set "PY=%~dp0runtime\python\python.exe"
if exist ".venv\Scripts\python.exe" set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" (
  echo Run "Setup ^(first time^).bat" first.
  pause
  exit /b 1
)

echo Installing PyInstaller...
"%PY%" -m pip install pyinstaller
if errorlevel 1 goto :failed

echo.
echo Building... (a few minutes)
"%PY%" -m PyInstaller --noconfirm --clean ^
  --name RoadInspectionDesktop ^
  --console ^
  --paths "%~dp0.." ^
  --collect-all onnxruntime ^
  --add-data "%~dp0models;models" ^
  --add-data "%~dp0..\app;app" ^
  "%~dp0run_desktop.py"
if errorlevel 1 goto :failed

echo.
echo Done: dist\RoadInspectionDesktop\RoadInspectionDesktop.exe
echo Copy any model .onnx into dist\RoadInspectionDesktop\models\ and double-click the exe.
echo The inspection database is written next to the exe, in data\app\inspections.db.
pause
exit /b 0

:failed
echo.
echo The build failed. The message above says why.
pause
exit /b 1
