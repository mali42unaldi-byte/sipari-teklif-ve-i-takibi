"""Excel içe/dışa aktarma. Sayfa adına değil, sütun başlıklarına bakar."""
import warnings
from io import BytesIO

import openpyxl
from openpyxl.styles import Font

from .db import Hata, islem, kod_duzelt, sade, sayi
from .isler import musteri_ekle, sayim

BASLIK = ["Stok Kodu", "Ürün Açıklaması", "Birim/Adet", "Birim", "Raf", "Mevcut Stok", "Kritik Seviye"]


def _metin(d):
    if isinstance(d, float) and d.is_integer():
        d = int(d)
    m = " ".join(str(d if d is not None else "").split())
    return "" if m.startswith("#") else m  # #N/A gibi hücre hataları


def _tablo(satirlar, gerekli):
    """Başlık satırını bulur; aynı başlık tekrar gelirse (üstteki giriş formu) sonuncusu geçerlidir."""
    baslik, veri = None, []
    for satir in satirlar:
        adlar = {sade(h): i for i, h in reversed(list(enumerate(satir))) if isinstance(h, str)}
        if gerekli <= adlar.keys():
            baslik, veri = adlar, []
        elif baslik:
            veri.append({ad: satir[i] if i < len(satir) else None for ad, i in baslik.items()})
    return veri


def ice_aktar(db, dosya):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            kitap = openpyxl.load_workbook(dosya, read_only=True, data_only=True)
            sayfalar = [[s[:30] for s in sayfa.iter_rows(values_only=True)] for sayfa in kitap.worksheets]
            kitap.close()
    except Exception:
        raise Hata("Dosya okunamadı. .xlsx veya .xlsm uzantılı bir Excel dosyası seçin.") from None

    ozet = dict(yeni_urun=0, guncel_urun=0, stok=0, yeni_musteri=0, personel=0, atlanan=0, cakisan=[])
    gorulen = {}
    bulundu = False
    with islem(db):
        for satirlar in sayfalar:
            for r in _tablo(satirlar, {"stok kodu", "urun aciklamasi"}):
                bulundu = True
                kod = kod_duzelt(_metin(r["stok kodu"]))
                ad = _metin(r["urun aciklamasi"])
                if not kod and not ad:
                    continue
                try:
                    if not kod or not ad:
                        raise Hata("eksik")
                    if gorulen.setdefault(kod, ad) != ad:
                        ozet["cakisan"].append(f"{kod} ({ad})")
                        continue
                    _urun(db, r, kod, ad, ozet)
                except Hata:
                    ozet["atlanan"] += 1
            for r in _tablo(satirlar, {"firma adi-unvani"}):
                bulundu = True
                ad = _metin(r["firma adi-unvani"])
                if ad:
                    adres = " ".join(filter(None, (_metin(r.get(a)) for a in ("adres", "ilce", "il"))))
                    ozet["yeni_musteri"] += musteri_ekle(
                        db, ad, adres, _metin(r.get("yetkili kisi")), _metin(r.get("telefon")))
            for r in _tablo(satirlar, {"calisan listesi"}):
                ad = _metin(r["calisan listesi"])
                if ad:
                    bulundu = True
                    ozet["personel"] += db.execute(
                        "INSERT OR IGNORE INTO personel (ad) VALUES (?)", (ad,)).rowcount
        if not bulundu:
            raise Hata("Dosyada 'Stok Kodu / Ürün Açıklaması' veya 'Firma Adı-Ünvanı' başlıkları bulunamadı.")
    return ozet


def _urun(db, r, kod, ad, ozet):
    birim = {"kg": "kg", "m": "m", "mt": "m", "ad": "ad", "tk": "tk"}.get(
        sade(r.get("birim")), _metin(r.get("birim"))[:12])
    bm = sayi(r.get("birim/adet"), bos=1)
    if bm <= 0:
        bm = 1
    # Boş hücre "değiştirme" demektir
    al = lambda a: None if r.get(a) in (None, "") else sayi(r[a])
    stok, kritik = al("mevcut stok"), al("kritik seviye")
    if (stok or 0) < 0 or (kritik or 0) < 0:
        raise Hata("eksi")
    u = db.execute("SELECT * FROM urun WHERE kod = ?", (kod,)).fetchone()
    raf = _metin(r.get("raf")) or (u["raf"] if u else "")
    kritik = kritik if kritik is not None else (u["kritik"] if u else 0)
    if u:
        birim, bm = birim or u["birim"], bm if r.get("birim/adet") not in (None, "") else u["birim_miktar"]
        db.execute("UPDATE urun SET ad=?, birim=?, birim_miktar=?, kritik=?, raf=?, arama=? WHERE id=?",
                   (ad, birim, bm, kritik, raf, sade(f"{kod} {ad} {raf}"), u["id"]))
        uid, eski = u["id"], u["mevcut"]
        ozet["guncel_urun"] += 1
    else:
        uid = db.execute("INSERT INTO urun (kod, ad, birim, birim_miktar, kritik, raf, arama) "
                         "VALUES (?,?,?,?,?,?,?)",
                         (kod, ad, birim or "ad", bm, kritik, raf, sade(f"{kod} {ad} {raf}"))).lastrowid
        eski = 0
        ozet["yeni_urun"] += 1
    if stok is not None and stok != eski:
        sayim(db, uid, stok, "Excel'den aktarıldı")
        ozet["stok"] += 1


def disa_aktar(db):
    kitap = openpyxl.Workbook()
    s = kitap.active
    s.title = "Stok"
    s.append(BASLIK)
    for h in s[1]:
        h.font = Font(bold=True)
    for u in db.execute("SELECT kod, ad, birim_miktar, birim, raf, mevcut, kritik FROM stok ORDER BY kod"):
        s.append(list(u))
        for h in s[s.max_row]:
            if isinstance(h.value, str):
                h.data_type = "s"  # '=' ile başlayan metin formül olmasın
    for sutun, en in zip("ABCDEFG", (22, 46, 12, 8, 14, 14, 14)):
        s.column_dimensions[sutun].width = en
    s.freeze_panes = "A2"
    cikti = BytesIO()
    kitap.save(cikti)
    cikti.seek(0)
    return cikti
