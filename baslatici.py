"""Sunucuyu arka planda çalıştırır, izler, gerekirse yeniden başlatır ve günceller.

Diğer programlar bununla veri klasöründeki *.istek dosyaları üzerinden konuşur.
"""
import json
import logging
import os
import subprocess
import sys
import time
import urllib.request
import webbrowser
from logging.handlers import RotatingFileHandler

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from istakip import ayar, guncelleme  # noqa: E402

log = logging.getLogger("baslatici")
GIZLI = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def adres():
    return f"http://localhost:{ayar.oku()['port']}"


def saglik():
    """Çalışan sürümü döner, çalışmıyorsa None."""
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
                f"http://127.0.0.1:{ayar.oku()['port']}/saglik", timeout=3) as y:
            d = json.load(y)
        return d["surum"] if d.get("uygulama") == "istakip" else None
    except Exception:
        return None


def bekle(kosul, sure):
    son = time.monotonic() + sure
    while time.monotonic() < son:
        if kosul():
            return True
        time.sleep(0.3)
    return False


def istek(ad):
    """İstek dosyası varsa siler ve True döner."""
    try:
        (ayar.VERI / f"{ad}.istek").unlink()
        return True
    except FileNotFoundError:
        return False
    except PermissionError:  # o anda yazılıyor; sonraki turda bakılır
        return False


def kilitle():
    """Aynı kurulumdan ikinci bir başlatıcı açılmasını engeller."""
    f = open(ayar.VERI / "baslatici.kilit", "a+")
    try:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return f
    except OSError:
        f.close()
        return None


class Sunucu:
    def __init__(self):
        self.p = None

    def ac(self):
        self.p = subprocess.Popen([sys.executable, "-m", "istakip.sunucu"], cwd=ayar.KOK,
                                  env={**os.environ, "ISTAKIP_COCUK": "1", "PYTHONDONTWRITEBYTECODE": "1"},
                                  stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL, creationflags=GIZLI)

    def kapat(self):
        if self.p:
            self.p.stdin.close()
            try:
                self.p.wait(5)
            except subprocess.TimeoutExpired:
                self.p.kill()
                self.p.wait()
            self.p = None

    def saglikli(self, surum, sure=40):
        bekle(lambda: saglik() == surum or self.p.poll() is not None, sure)
        return saglik() == surum


def guncelle(sunucu):
    """Yeni sürümü kurar. Sunucu kapalı döner; açılmazsa eski sürüme geri alır."""
    yeni = guncelleme.kontrol(6)
    if not yeni:
        return
    try:
        kaynak, yeni = guncelleme.indir()
    except Exception as e:
        log.exception("Güncelleme indirilemedi")
        guncelleme.durum_yaz(hata=f"Güncelleme indirilemedi: {e}")
        return
    log.warning("Güncelleniyor: %s -> %s", ayar.surum(), yeni)
    sunucu.kapat()
    try:
        from istakip import db
        if db.DB.exists():
            db.yedekle("guncelleme-oncesi.db")
        guncelleme.uygula(kaynak)
        sunucu.ac()
        if not sunucu.saglikli(yeni):
            raise RuntimeError("yeni sürüm açılmadı")
        guncelleme.durum_yaz(yeni=None, hata="", atla=None)
        log.warning("Güncelleme tamam: %s", yeni)
    except Exception as e:
        log.exception("Güncelleme başarısız, eski sürüme dönülüyor")
        sunucu.kapat()
        guncelleme.geri_al()
        guncelleme.durum_yaz(hata=f"{yeni} kurulamadı, önceki sürüme dönüldü ({e})", atla=yeni)


def main():
    ayar.VERI.mkdir(parents=True, exist_ok=True)
    ac = "--ac" in sys.argv
    if saglik():
        if ac:
            webbrowser.open(adres())
        return 0
    kilit = kilitle()
    if not kilit:  # başka bir başlatıcı şu an açılıyor
        if bekle(saglik, 60) and ac:
            webbrowser.open(adres())
        return 0
    log.addHandler(RotatingFileHandler(ayar.VERI / "baslatici.log", maxBytes=500_000, backupCount=1,
                                       encoding="utf-8"))
    log.handlers[0].setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    for ad in ("durdur", "guncelle", "yeniden"):
        istek(ad)

    sunucu = Sunucu()
    if ayar.KURULU and ayar.oku()["otomatik_guncelle"] and "--guncelleme-yok" not in sys.argv:
        yeni = guncelleme.kontrol(4)
        if yeni and yeni != guncelleme.durum().get("atla"):
            guncelle(sunucu)
    if not sunucu.p:
        sunucu.ac()
    if ac and bekle(saglik, 40):
        webbrowser.open(adres())

    acilislar = []
    try:
        while not istek("durdur"):
            if istek("guncelle") and ayar.KURULU:
                guncelle(sunucu)
            if istek("yeniden"):
                sunucu.kapat()
            if sunucu.p is None:
                sunucu.ac()
            elif sunucu.p.poll() is not None:
                an = time.monotonic()
                acilislar = [t for t in acilislar if an - t < 300] + [an]
                log.error("Sunucu kapandı (kod %s), yeniden açılıyor", sunucu.p.returncode)
                time.sleep(min(60, 2 ** len(acilislar)))
                sunucu.ac()
            time.sleep(1)
    finally:
        sunucu.kapat()
        kilit.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
