"""Kurulu program için komutlar: durdur | guncelle | ayarlar | kaldir"""
import getpass
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from baslatici import adres, bekle, kilitle, saglik  # noqa: E402
from istakip import ayar, guncelleme  # noqa: E402

KURAL = "IsTakip"


def iste(ad):
    ayar.VERI.mkdir(parents=True, exist_ok=True)
    (ayar.VERI / f"{ad}.istek").write_text("1", encoding="utf-8")


def calisiyor():
    k = kilitle()
    if k:
        k.close()
    return k is None


def durdur():
    if not calisiyor():
        return True
    iste("durdur")
    return bekle(lambda: not calisiyor(), 30)


def powershell(kod, **ortam):
    """Değerler ortam değişkeniyle geçer; tırnak ve Türkçe karakter sorunu olmaz."""
    return subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", kod],
                          env={**os.environ, **ortam}).returncode == 0


def kisayol(baslangic=True):
    if os.name != "nt":
        return True
    return powershell("""
$ErrorActionPreference = 'Stop'
$w = New-Object -ComObject WScript.Shell
function Yap($klasor, $arg) {
  $k = $w.CreateShortcut((Join-Path ([Environment]::GetFolderPath($klasor)) 'Is Takip.lnk'))
  $k.TargetPath = $env:IT_PY; $k.Arguments = $arg; $k.WorkingDirectory = $env:IT_BASE
  $k.IconLocation = $env:IT_IKON; $k.Save()
}
$b = '"' + $env:IT_BAS + '"'
Yap 'Desktop' "$b --ac"
Yap 'Programs' "$b --ac"
if ($env:IT_OTO -eq '1') { Yap 'Startup' $b }
""", IT_PY=str(ayar.BASE / "python" / "pythonw.exe"), IT_BAS=str(ayar.KOK / "baslatici.py"),
                      IT_BASE=str(ayar.BASE), IT_IKON=str(ayar.KOK / "istakip" / "static" / "ikon.ico"),
                      IT_OTO="1" if baslangic else "0")


def kisayol_sil():
    if os.name == "nt":
        powershell("foreach ($k in 'Desktop','Programs','Startup') { Remove-Item -ErrorAction "
                   "SilentlyContinue (Join-Path ([Environment]::GetFolderPath($k)) 'Is Takip.lnk') }")


def guvenlik_duvari(port=None):
    """Yalnızca yerel ağdan erişim için kural (yönetici onayı ister). port=None kuralı siler."""
    if os.name != "nt":
        return True
    if port is None and subprocess.run(["netsh", "advfirewall", "firewall", "show", "rule", f"name={KURAL}"],
                                       capture_output=True).returncode:
        return True  # silinecek kural yok, boşuna onay isteme
    komut = f"netsh advfirewall firewall delete rule name={KURAL}"
    if port:
        komut += (f" & netsh advfirewall firewall add rule name={KURAL} dir=in action=allow protocol=TCP "
                  f"localport={port} remoteip=localsubnet profile=any")
    return powershell("try { $p = Start-Process cmd -ArgumentList ('/c ' + $env:IT_KOMUT) -Verb RunAs "
                      "-WindowStyle Hidden -Wait -PassThru -ErrorAction Stop; exit $p.ExitCode } catch { exit 1 }",
                      IT_KOMUT=komut)


def port_sor(varsayilan):
    while True:
        m = input(f"  Port numarası [{varsayilan}]: ").strip()
        port = int(m) if m.isdigit() else (varsayilan if not m else 0)
        if not ayar.port_gecerli(port):
            print("  1024 ile 65535 arasında bir sayı yazın.")
        elif not ayar.port_bos(port):
            oneri = next((p for p in range(port + 1, min(port + 200, 65536)) if ayar.port_bos(p)), 5050)
            print(f"  {port} başka bir program tarafından kullanılıyor. Öneri: {oneri}")
            varsayilan = oneri
        else:
            return port


def evet_mi(soru, varsayilan):
    m = input(f"  {soru} ({'E/h' if varsayilan else 'e/H'}): ").strip().lower()
    return varsayilan if not m else m[0] in "ey"


def sifre_sor():
    from werkzeug.security import generate_password_hash
    while True:
        s = getpass.getpass("  Şifre (en az 6 karakter, yazarken görünmez): ")
        if len(s) < 6:
            print("  Şifre en az 6 karakter olmalı.")
        elif getpass.getpass("  Şifre tekrar: ") != s:
            print("  Şifreler aynı değil.")
        else:
            return generate_password_hash(s)


def ayarlar():
    c = ayar.oku()
    print(f"\n  İş Takip {ayar.surum()} — {'çalışıyor: ' + adres() if saglik() else 'kapalı'}\n")
    print("  1) Portu değiştir\n  2) Telefon / ağ erişimini "
          + ("kapat" if c["ag_erisimi"] else "aç") + "\n  3) Şifreyi değiştir (unuttuysanız da buradan)\n  0) Çık\n")
    secim = input("  Seçiminiz: ").strip()
    if secim == "1":
        c = ayar.yaz(port=port_sor(c["port"]))
        if c["ag_erisimi"] and not guvenlik_duvari(c["port"]):
            print("  Güvenlik duvarı kuralı güncellenemedi; telefondan erişim çalışmayabilir.")
    elif secim == "2":
        if c["ag_erisimi"]:
            guvenlik_duvari()
            ayar.yaz(ag_erisimi=False)
        else:
            if not c["sifre"]:
                print("  Ağ erişimi için şifre belirlemelisiniz.")
                ayar.yaz(sifre=sifre_sor())
            if not guvenlik_duvari(c["port"]):
                print("  Güvenlik duvarı izni verilmedi; telefondan erişim çalışmayabilir.")
            ayar.yaz(ag_erisimi=True)
    elif secim == "3":
        ayar.yaz(sifre=sifre_sor())
    else:
        return
    if calisiyor():
        iste("yeniden")
        time.sleep(3)
        bekle(saglik, 40)
    c = ayar.oku()
    print(f"\n  Kaydedildi. Adres: {adres()}")
    if c["ag_erisimi"] and ayar.yerel_ip():
        print(f"  Telefondan (aynı Wi-Fi): http://{ayar.yerel_ip()}:{c['port']}")


def guncelle():
    eski = ayar.surum()
    print(f"  Kurulu sürüm: {eski}. GitHub kontrol ediliyor...")
    if not calisiyor():
        print("  Önce programı başlatın (BASLAT.bat).")
        return 1
    yeni = guncelleme.kontrol()
    if not yeni:
        print("  " + (guncelleme.durum().get("hata") or "Program güncel."))
        return 1 if guncelleme.durum().get("hata") else 0
    print(f"  Yeni sürüm {yeni} kuruluyor...")
    guncelleme.durum_yaz(atla=None)  # elle istenince daha önce açılmayan sürüm de yeniden denenir
    iste("guncelle")
    # "hata" kaydını yeniden açılan sunucunun kontrolü silebilir; başarısızlığı "atla" kesin gösterir.
    # GitHub'ın numara önbelleği geç kalabilir; inen paket "yeni"den de yeni olabilir
    bitti = lambda: ayar.surum() != eski and saglik() == ayar.surum()

    def hata():
        d = guncelleme.durum()
        return f"{d['atla']} kurulamadı, önceki sürüme dönüldü" if d.get("atla") else d.get("hata")
    bekle(lambda: hata() or bitti(), 600)
    sorun = hata()
    if not sorun and bitti():
        print(f"  Güncelleme tamamlandı: {ayar.surum()}")
        return 0
    print("  Olmadı: " + (sorun or "zaman aşımı"))
    return 1


def main():
    komut = sys.argv[1] if len(sys.argv) > 1 else ""
    if komut == "durdur":
        tamam = durdur()
        print("  Program durduruldu." if tamam else "  Program durdurulamadı.")
        return 0 if tamam else 1
    if komut == "guncelle":
        return guncelle()
    if komut == "ayarlar":
        return ayarlar() or 0
    if komut == "kaldir":
        if not durdur():
            print("  Program durdurulamadı.")
            return 1
        kisayol_sil()
        guvenlik_duvari()
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (KeyboardInterrupt, EOFError):
        sys.exit(1)
