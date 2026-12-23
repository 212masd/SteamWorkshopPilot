@echo off
chcp 65001 >nul
cd /d "%~dp0"

rem Bootstrap only. All business logic lives in src\*.py
set "PYCMD=py -3"
where py >nul 2>nul
if errorlevel 1 set "PYCMD=python"

%PYCMD% src\main.py --appid 3117820 --target 70 --pages 12 %*
set "RC=%ERRORLEVEL%"

echo.
echo Done. Exit code: %RC%
echo Output folder: output\
pause
