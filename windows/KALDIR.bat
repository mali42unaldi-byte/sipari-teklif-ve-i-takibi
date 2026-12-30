@echo off
setlocal
chcp 65001 >nul
set PYTHONUTF8=1
cd /d "%~dp0"
if not exist "uygulama\yonet.py" exit /b 1
if /i "%~1"=="--sessiz" goto kaldir
echo.
echo   Is Takip kaldirilacak. Kayitlariniz "veri" klasorunde kalir.
choice /c EH /n /m "  Devam edilsin mi? (E/H): "
if errorlevel 2 exit /b 1
:kaldir
"python\python.exe" "uygulama\yonet.py" kaldir
if errorlevel 1 (
  echo   Kaldirilamadi.
  exit /b 1
)
rmdir /s /q uygulama
rmdir /s /q python
del /q BASLAT.bat DURDUR.bat AYARLAR.bat GUNCELLE.bat 2>nul
echo   Kaldirildi. Kayitlariniz: %~dp0veri
if /i not "%~1"=="--sessiz" pause
(goto) 2>nul & del "%~f0"
