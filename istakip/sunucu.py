"""Sunucu süreci (baslatici.py tarafından açılır): python -m istakip.sunucu"""
import logging
import os
import threading
from logging.handlers import RotatingFileHandler

from . import ayar


def _ebeveyni_izle():
    """Başlatıcı kapanırsa sunucu da kapansın (boru kapanınca read döner)."""
    try:
        while os.read(0, 1):
            pass
    except OSError:
        return
    os._exit(0)


def main():
    ayar.VERI.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s", handlers=[
        RotatingFileHandler(ayar.VERI / "sunucu.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8")])
    if os.environ.get("ISTAKIP_COCUK"):
        threading.Thread(target=_ebeveyni_izle, daemon=True).start()
    try:
        from waitress import serve

        from .web import arka_plan, olustur
        app = olustur()
        threading.Thread(target=arka_plan, daemon=True).start()
        c = ayar.oku()
        # Şifre yoksa ağa asla açılmaz
        host = "0.0.0.0" if c["ag_erisimi"] and c["sifre"] else "127.0.0.1"
        serve(app, host=host, port=c["port"], threads=8, ident="IsTakip")
    except Exception:
        logging.exception("Sunucu açılamadı")
        raise


if __name__ == "__main__":
    main()
