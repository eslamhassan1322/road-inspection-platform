@echo off
rem Double-click this to start the offline desktop application.
rem Nothing is installed here: run "Setup (first time).bat" once before this.
setlocal
cd /d "%~dp0"
title Road Damage Detection - offline desktop

rem ---- find a Python, preferring the private one this folder installed ----
set "PY="
if exist "%~dp0.venv\Scripts\python.exe" set "PY=%~dp0.venv\Scripts\python.exe"
if defined PY goto :have_python
if exist "%~dp0runtime\python\python.exe" set "PY=%~dp0runtime\python\python.exe"
if defined PY goto :have_python
where py >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if defined PY goto :have_python
where python >nul 2>nul
if not errorlevel 1 set "PY=python"
if defined PY goto :have_python

echo.
echo Python was not found on this computer.
echo Run "Setup (first time).bat" once, then start this again.
echo.
pause
exit /b 1

:have_python
echo ================================================================
echo   Road Damage Detection - offline desktop application
echo ================================================================
echo.
echo   What should the detector look at?
echo.
echo     1   Live camera        (the main demo)
echo     2   A video file       (if the camera or the light fails)
echo     3   A folder of photos (a survey of one road)
echo.
set "CHOICE=1"
set /p CHOICE=Choose 1, 2 or 3 [1]: 
if "%CHOICE%"=="" set "CHOICE=1"

set "ARGS="
if "%CHOICE%"=="2" goto :ask_video
if "%CHOICE%"=="3" goto :ask_folder
goto :ask_location

:ask_video
echo.
set "VIDEO="
set /p VIDEO=Full path to the video file (for example C:\demo\road.mp4): 
set "ARGS=--video "%VIDEO%""
goto :ask_location

:ask_folder
echo.
set "FOLDER="
set /p FOLDER=Full path to the folder of photos: 
set "ARGS=--folder "%FOLDER%""
goto :ask_location

:ask_location
echo.
set "LOCATION="
set /p LOCATION=Road or place name to store with the records (or press Enter to skip): 
if not defined LOCATION goto :ask_road
set "ARGS=%ARGS% --location "%LOCATION%""

:ask_road
echo.
echo   Road type for the priority score: 1 local, 2 arterial, 3 highway
set "ROAD=1"
set /p ROAD=Choose 1, 2 or 3 [1]: 
if "%ROAD%"=="2" set "ARGS=%ARGS% --road-type arterial"
if "%ROAD%"=="3" set "ARGS=%ARGS% --road-type highway"

if exist "models\best.onnx" goto :start
if not exist "models\smoke.onnx" goto :nofallback
echo.
echo   NOTE: only a SMOKE checkpoint is installed. The window will say so in red.
echo         That model proves the pipeline works; it is not the trained model.
goto :start

:nofallback
echo.
echo   NOTE: no ONNX export in models\ , so the app will run weights\best.pt directly.
echo         That needs PyTorch and Ultralytics installed. To run without them, export once:
echo             python desktop\export_model.py weights\best.pt

:start
echo.
echo Starting... (the window opens in a moment, Q quits)
echo.
%PY% "run_desktop.py" %ARGS%
set "CODE=%ERRORLEVEL%"
echo.
if not "%CODE%"=="0" goto :problem
echo Closed.
pause
exit /b 0

:problem
echo The application stopped with code %CODE%. The message above says why.
pause
exit /b %CODE%
