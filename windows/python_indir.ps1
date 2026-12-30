# Tasinabilir Python'u (resmi NuGet paketi) indirir. Yonetici izni gerekmez, sistemi degistirmez.
param([Parameter(Mandatory)][string]$Hedef)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$surum = '3.13.9'
$ozet = 'EA7541C98F77B6F344460B88DB6E677573069979BCBF0BA18747CC2C125ABA25'
if (-not [Environment]::Is64BitOperatingSystem) { Write-Host '  HATA: 64 bit Windows gerekli.'; exit 1 }
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$gecici = Join-Path $env:TEMP ('istakip-' + [guid]::NewGuid())
New-Item -ItemType Directory $gecici | Out-Null
try {
  $zip = Join-Path $gecici 'python.zip'
  Invoke-WebRequest -UseBasicParsing "https://api.nuget.org/v3-flatcontainer/python/$surum/python.$surum.nupkg" -OutFile $zip
  if ((Get-FileHash $zip -Algorithm SHA256).Hash -ne $ozet) { throw 'Indirilen dosya bozuk (SHA256 uyusmuyor).' }
  Expand-Archive $zip (Join-Path $gecici 'p')
  if (Test-Path $Hedef) { Remove-Item -Recurse -Force $Hedef }
  New-Item -ItemType Directory -Force (Split-Path $Hedef) | Out-Null
  Copy-Item -Recurse (Join-Path $gecici 'p\tools') $Hedef
} catch {
  Write-Host "  HATA: $($_.Exception.Message)"; exit 1
} finally {
  Remove-Item -Recurse -Force $gecici -ErrorAction SilentlyContinue
}
