@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1
where py >nul 2>nul
if %errorlevel%==0 (
    py -3 src\subscribe.py --menu
) else (
    python src\subscribe.py --menu
)
pause
