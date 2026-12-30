"""GitHub üzerinden güncelleme.

Depodaki varsayılan dalın VERSION dosyası bu sürümden yeniyse ZIP indirilir. Dosya
değişimini baslatici.py yapar; yeni sürüm açılmazsa eskisine otomatik dönülür.
"""
import os
import re
import shutil
import ssl
import subprocess
import sys
import urllib.request
import zipfile
from datetime import datetime

from . import ayar

DURUM = ayar.VERI / "guncelleme.json"
INDIRME = ayar.VERI / "guncelleme"
ONCEKI = ayar.VERI / "yedek" / "onceki_surum"
PAKET = ["istakip", "windows", "baslatici.py", "yonet.py", "kur.py", "KUR.bat",
         "requirements.txt", "VERSION", "README.md"]
ZORUNLU = ["istakip", "windows", "baslatici.py", "yonet.py", "requirements.txt", "VERSION"]


def durum():
    return ayar.json_oku(DURUM)


def durum_yaz(**d):
    ayar.json_yaz(DURUM, {**durum(), **d})


def _ac(tur, zaman_asimi):
    depo = ayar.oku()["depo"]
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", depo):
        raise ValueError("Depo adı geçersiz")
    kok = os.environ.get("ISTAKIP_GUNCELLEME_URL")  # yalnızca testler için
    if kok:
        url = f"{kok}/{tur}"
    elif tur == "VERSION":
        url = f"https://raw.githubusercontent.com/{depo}/HEAD/VERSION"
    else:
        url = f"https://codeload.github.com/{depo}/zip/HEAD"
    ctx = ssl.create_default_context()
    try:
        import certifi
        ctx.load_verify_locations(certifi.where())
    except ImportError:
        pass
    istek = urllib.request.Request(url, headers={"User-Agent": "IsTakip", "Cache-Control": "no-cache"})
    return urllib.request.urlopen(istek, timeout=zaman_asimi, context=ctx)


def cozumle(s):
    if not re.fullmatch(r"\d+\.\d+\.\d+", s or ""):
        raise ValueError(f"Geçersiz sürüm: {s[:40]!r}")
    return tuple(map(int, s.split(".")))


def kontrol(zaman_asimi=10):
    """Yeni sürüm varsa numarasını, yoksa None döner."""
    zaman = datetime.now().strftime("%Y-%m-%d %H:%M")
    try:
        with _ac("VERSION", zaman_asimi) as y:
            yeni = y.read(64).decode("utf-8").strip()
        yeni = yeni if cozumle(yeni) > cozumle(ayar.surum()) else None
    except Exception as e:
        durum_yaz(son_kontrol=zaman, hata=f"GitHub'a ulaşılamadı ({type(e).__name__})")
        return None
    durum_yaz(son_kontrol=zaman, hata="", yeni=yeni)
    return yeni


def indir():
    """ZIP'i indirip doğrular; hazır klasörün yolunu ve sürümünü döner."""
    shutil.rmtree(INDIRME, ignore_errors=True)
    INDIRME.mkdir(parents=True)
    zip_yolu = INDIRME / "paket.zip"
    with _ac("zip", 60) as y, open(zip_yolu, "wb") as f:
        shutil.copyfileobj(y, f)
    with zipfile.ZipFile(zip_yolu) as z:
        z.extractall(INDIRME / "icerik")
    zip_yolu.unlink()
    kok = next(p for p in (INDIRME / "icerik").iterdir() if p.is_dir())
    eksik = [p for p in ZORUNLU if not (kok / p).exists()]
    if eksik:
        raise ValueError(f"Paket eksik: {', '.join(eksik)}")
    s = ayar.surum(kok)
    if cozumle(s) <= cozumle(ayar.surum()):
        raise ValueError("İndirilen paket daha yeni değil")
    for py in kok.rglob("*.py"):
        compile(py.read_text(encoding="utf-8"), str(py), "exec")
    return kok, s


def kopyala(kaynak, hedef):
    hedef.mkdir(parents=True, exist_ok=True)
    for ad in PAKET:
        k, h = kaynak / ad, hedef / ad
        if h.is_dir():
            shutil.rmtree(h)
        if k.is_dir():
            shutil.copytree(k, h, ignore=shutil.ignore_patterns("__pycache__"))
        elif k.exists():
            shutil.copy2(k, h)


def bat_kopyala(uygulama, base):
    """Kısayol .bat dosyalarını kurulum klasörünün üstüne koyar (değişmeyene dokunmaz)."""
    for b in (uygulama / "windows").glob("*.bat"):
        h = base / b.name
        if not h.exists() or h.read_bytes() != b.read_bytes():
            shutil.copyfile(b, h)


def bagimlilik_kur(gereksinim):
    python = sys.executable.replace("pythonw.exe", "python.exe")
    subprocess.run([python, "-m", "pip", "install", "--disable-pip-version-check", "-q", "-r", str(gereksinim)],
                   check=True, stdin=subprocess.DEVNULL, capture_output=True, timeout=600,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def uygula(kaynak):
    eski_req = (ayar.KOK / "requirements.txt").read_bytes()
    shutil.rmtree(ONCEKI, ignore_errors=True)
    kopyala(ayar.KOK, ONCEKI)
    if (kaynak / "requirements.txt").read_bytes() != eski_req:
        bagimlilik_kur(kaynak / "requirements.txt")
    kopyala(kaynak, ayar.KOK)
    bat_kopyala(ayar.KOK, ayar.BASE)


def geri_al():
    if not (ONCEKI / "VERSION").exists():
        return
    degisti = (ONCEKI / "requirements.txt").read_bytes() != (ayar.KOK / "requirements.txt").read_bytes() \
        if (ayar.KOK / "requirements.txt").exists() else True
    kopyala(ONCEKI, ayar.KOK)
    bat_kopyala(ayar.KOK, ayar.BASE)
    if degisti:
        bagimlilik_kur(ayar.KOK / "requirements.txt")
