@echo off
setlocal
title Is Takip Kurulumu
chcp 65001 >nul
set PYTHONUTF8=1
set "KAYNAK=%~dp0"
if not defined ISTAKIP_HEDEF set "ISTAKIP_HEDEF=%LOCALAPPDATA%\IsTakip"
set "PY=%ISTAKIP_HEDEF%\python\python.exe"

echo.
echo   ==============================
echo     Is Takip - Kurulum
echo   ==============================
echo.
if not exist "%KAYNAK%kur.py" goto zip

if exist "%ISTAKIP_HEDEF%\uygulama\yonet.py" if exist "%PY%" (
  echo   Calisan program durduruluyor...
  "%PY%" "%ISTAKIP_HEDEF%\uygulama\yonet.py" durdur
  if errorlevel 1 goto hata
)

if not exist "%PY%" (
  echo   [1/3] Python indiriliyor, yaklasik 14 MB...
  powershell -NoProfile -ExecutionPolicy Bypass -File "%KAYNAK%windows\python_indir.ps1" -Hedef "%ISTAKIP_HEDEF%\python"
  if errorlevel 1 goto hata
)

echo   [2/3] Gerekli paketler kuruluyor...
"%PY%" -m pip install --disable-pip-version-check --no-warn-script-location -q -r "%KAYNAK%requirements.txt"
if errorlevel 1 goto hata

echo   [3/3] Ayarlar
echo.
"%PY%" "%KAYNAK%kur.py" --hedef "%ISTAKIP_HEDEF%" %*
if errorlevel 1 goto hata
if /i not "%~1"=="--sessiz" pause
exit /b 0

:zip
echo   Once ZIP dosyasina sag tiklayip "Tumunu ayikla" deyin,
echo   sonra acilan klasordeki KUR.bat dosyasini calistirin.
goto son

:hata
echo.
echo   Kurulum tamamlanamadi. Internet baglantinizi kontrol edip tekrar deneyin.
:son
if /i not "%~1"=="--sessiz" pause
exit /b 1
