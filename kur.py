"""Kurulumun ikinci adımı (KUR.bat, Python'u hazırladıktan sonra bunu çalıştırır)."""
import argparse
import os
import subprocess
import sys
import webbrowser
from pathlib import Path

KAYNAK = Path(__file__).resolve().parent


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--hedef", required=True)
    a.add_argument("--sessiz", action="store_true")
    a.add_argument("--port", type=int)
    a.add_argument("--ag-sifresi", help="Verilirse telefon/ağ erişimi bu şifreyle açılır")
    a = a.parse_args()
    hedef = Path(a.hedef).resolve()
    os.environ["ISTAKIP_VERI"] = str(hedef / "veri")
    sys.path.insert(0, str(KAYNAK))
    from istakip import ayar, guncelleme
    import yonet

    eski = ayar.CONFIG.exists()
    c = ayar.oku()
    if a.sessiz:
        port = a.port or c["port"]
        if not ayar.port_gecerli(port) or not ayar.port_bos(port):
            print(f"  HATA: {port} portu kullanılamıyor.")
            return 1
        ag, baslangic = bool(a.ag_sifresi) or c["ag_erisimi"], True
        sifre = c["sifre"]
        if a.ag_sifresi:
            from werkzeug.security import generate_password_hash
            sifre = generate_password_hash(a.ag_sifresi)
    else:
        if eski:
            print("  Mevcut kurulum bulundu; kayıtlarınız korunacak.\n")
        print("  Boş bırakıp Enter'a basarsanız köşeli parantezdeki / büyük harfli seçenek kullanılır.\n")
        port = yonet.port_sor(a.port or c["port"])
        ag = yonet.evet_mi("Telefon ve ağdaki diğer bilgisayarlar da bağlansın mı?", c["ag_erisimi"])
        sifre = c["sifre"]
        if ag and not sifre:
            print("  Ağdan bağlananlar için bir şifre belirleyin.")
            sifre = yonet.sifre_sor()
        baslangic = yonet.evet_mi("Bilgisayar açılınca program kendiliğinden başlasın mı?", True)

    print("\n  Dosyalar kopyalanıyor...")
    uygulama = hedef / "uygulama"
    if KAYNAK != uygulama:
        guncelleme.kopyala(KAYNAK, uygulama)
    guncelleme.bat_kopyala(uygulama, hedef)
    ayar.yaz(port=port, ag_erisimi=ag, sifre=sifre)
    ayar.KOK, ayar.BASE = uygulama, hedef
    yonet.kisayol_sil()
    if not yonet.kisayol(baslangic):
        print("  Uyarı: kısayol oluşturulamadı; BASLAT.bat ile açabilirsiniz.")
    if ag:
        print("  Güvenlik duvarı izni için Windows onay isteyecek, 'Evet' deyin...")
        if not yonet.guvenlik_duvari(port):
            print("  Uyarı: izin verilmedi; telefondan erişim çalışmayabilir (AYARLAR.bat ile tekrar deneyin).")
    elif not a.sessiz:
        yonet.guvenlik_duvari()

    print("  Program başlatılıyor...")
    ortam = {k: v for k, v in os.environ.items() if k != "ISTAKIP_VERI"}
    pyw = hedef / "python" / "pythonw.exe"
    subprocess.Popen([str(pyw) if pyw.exists() else sys.executable, str(uygulama / "baslatici.py"),
                      "--guncelleme-yok"], cwd=hedef, env=ortam, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True,
                     **({"creationflags": subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP}
                        if os.name == "nt" else {"start_new_session": True}))
    if not yonet.bekle(yonet.saglik, 60):
        print(f"\n  Program açılamadı. Ayrıntı: {ayar.VERI / 'sunucu.log'}")
        return 1
    print(f"\n  KURULUM TAMAM\n\n  Bu bilgisayardan: {yonet.adres()}")
    if ag and ayar.yerel_ip():
        print(f"  Telefondan (aynı Wi-Fi): http://{ayar.yerel_ip()}:{port}")
    print(f"  Kurulum klasörü: {hedef}\n")
    if not a.sessiz:
        webbrowser.open(yonet.adres())
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (KeyboardInterrupt, EOFError):
        print("\n  Kurulum iptal edildi.")
        sys.exit(1)
