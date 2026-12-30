@echo off
chcp 65001 >nul
set PYTHONUTF8=1
cd /d "%~dp0"
"python\python.exe" "uygulama\yonet.py" guncelle
set SONUC=%ERRORLEVEL%
if /i not "%~1"=="--sessiz" pause
exit /b %SONUC%
