@echo off
chcp 65001 >nul
set PYTHONUTF8=1
cd /d "%~dp0"
"python\python.exe" "uygulama\yonet.py" durdur
if /i not "%~1"=="--sessiz" timeout /t 3 >nul
