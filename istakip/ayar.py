"""Klasör yapısı ve config.json.

Kurulu yapı:  <kurulum>/python, <kurulum>/uygulama (bu kod), <kurulum>/veri
Güncelleme yalnızca "uygulama" klasörünü değiştirir; "veri" klasörüne dokunmaz.
"""
import json
import os
import secrets
import socket
from pathlib import Path

KOK = Path(__file__).resolve().parent.parent
KURULU = KOK.name == "uygulama"
BASE = KOK.parent if KURULU else KOK
VERI = Path(os.environ.get("ISTAKIP_VERI") or BASE / "veri")
CONFIG = VERI / "config.json"

VARSAYILAN = {
    "port": 5000,
    "ag_erisimi": False,
    "sifre": "",
    "secret": "",
    "otomatik_guncelle": True,
    "depo": "mali42unaldi-byte/sipari-teklif-ve-i-takibi",
}


def surum(kok=KOK):
    try:
        return (Path(kok) / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return "0.0.0"


def json_oku(yol):
    try:
        return json.loads(Path(yol).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def json_yaz(yol, deger):
    yol = Path(yol)
    yol.parent.mkdir(parents=True, exist_ok=True)
    gecici = yol.with_name(f"{yol.name}.{os.getpid()}.tmp")
    gecici.write_text(json.dumps(deger, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(gecici, yol)


def oku():
    return {**VARSAYILAN, **json_oku(CONFIG)}


def yaz(**degisen):
    c = {**oku(), **degisen}
    if not c["secret"]:
        c["secret"] = secrets.token_hex(32)
    json_yaz(CONFIG, c)
    return c


def port_gecerli(port):
    return isinstance(port, int) and 1024 <= port <= 65535


def port_bos(port):
    """Porta gerçekten bağlanılabiliyor mu? (Windows'ta ayrılmış portları da yakalar)"""
    for adres in ("127.0.0.1", "0.0.0.0"):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind((adres, port))
            except OSError:
                return False
    return True


def yerel_ip():
    """Bu bilgisayarın yerel ağ adresi (paket gönderilmez)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("10.255.255.255", 1))
            ip = s.getsockname()[0]
        except OSError:
            return None
    return None if ip.startswith("127.") else ip
