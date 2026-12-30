"""Excel içe/dışa aktarma. Sayfa adına değil, sütun başlıklarına bakar."""
import logging
import os
import re
import warnings
import zipfile
from io import BytesIO
from pathlib import Path

import openpyxl
from openpyxl.styles import Font

from . import ayar, fiyat, takim
from .db import Hata, islem, kod_duzelt, sade, sayi, simdi, yedekle
from .isler import musteri_ekle, sayim

BASLIK = ["Stok Kodu", "Ürün Açıklaması", "Birim/Adet", "Birim", "Raf", "Mevcut Stok", "Kritik Seviye", "Fiyat Endeksi", "Boy (mm)"]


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


def _fiyat_oku(dosya):
    """Fiyat kodlarını formülleriyle, iskonto/vade oranlarını ve liste fiyatlarını okur."""
    sonuc = dict(kodlar={}, liste={}, oran=None, kur=None, takim=[])
    formullu = openpyxl.load_workbook(dosya, read_only=True)
    degerli = openpyxl.load_workbook(dosya, read_only=True, data_only=True)
    for sayfa in degerli.worksheets:
        deger = [[c for c in s[:30]] for s in sayfa.iter_rows(values_only=True, max_row=1000)]
        hucre = {}
        for i, s in enumerate(deger):
            for j, x in enumerate(s):
                if isinstance(x, str):
                    hucre.setdefault(sade(x), []).append((i, j))
        al = lambda i, j: deger[i][j] if i < len(deger) and j < len(deger[i]) else None
        sayi_mi = lambda x: isinstance(x, (int, float)) and not isinstance(x, bool)
        for i, j in hucre.get("guncel dolar kuru", []):
            if sayi_mi(al(i + 1, j)):
                sonuc["kur"] = al(i + 1, j)
        for i, j in hucre.get("iskonto ve vade listesi", []):
            oran = [[al(i + a, j + 1 + b) for b in range(5)] for a in (1, 2, 3)]
            oran[2][0] = 0  # Excel'de peşin sütunu 1 çarpanıdır
            if all(sayi_mi(x) for s in oran for x in s):
                sonuc["oran"] = dict(zip(("profil", "sdm", "vade"), oran))
        for i, j in hucre.get("liste fiyati", []):
            if sade(al(i, j - 1)) == "stok kodu":
                for r in range(i + 1, len(deger)):
                    if al(r, j - 1) not in (None, "") and sayi_mi(al(r, j)):
                        sonuc["liste"][kod_duzelt(_metin(al(r, j - 1)))] = al(r, j)
        if "fiyat kodu" in hucre:
            i, j = hucre["fiyat kodu"][-1]  # üstteki giriş formu değil, asıl tablo
            formul = [list(s[:30]) for s in formullu[sayfa.title].iter_rows(values_only=True, max_row=1000)]
            satir_kod = {r: kod_duzelt(al(r, j)) for r in range(i + 1, len(deger)) if al(r, j)}
            for r, kod in satir_kod.items():
                if not sayi_mi(al(r, j + 2)):
                    continue
                f = str(formul[r][j + 2]).replace("$", "").replace(" ", "")
                k = dict(ad=_metin(al(r, j + 1)) or kod, baz=None, carpan=1, dolar=0, tl=0)
                kod_no = lambda no: satir_kod.get(int(no) - 1)
                if (m := re.fullmatch(r"=\(\([A-Z]+(\d+)\*[A-Z]+\d+\)\+[A-Z]+\d+\)/[A-Z]+\d+", f)) and kod_no(m[1]):
                    k.update(baz=kod_no(m[1]), tl=al(r, j + 3) or 0)
                elif m := re.fullmatch(r"=([\d.]+)/[A-Z]+\d+", f):
                    k["tl"] = float(m[1])
                elif (m := re.fullmatch(r"=[A-Z]+(\d+)([*+])([\d.]+)", f)) and kod_no(m[1]):
                    k.update(baz=kod_no(m[1]), **({"carpan": float(m[3])} if m[2] == "*" else {"dolar": float(m[3])}))
                else:
                    k["dolar"] = al(r, j + 2)
                sonuc["kodlar"][kod] = k
    # Teklif formunun başlığı, banka hesapları ve alt notları
    if "NewOrder" in degerli.sheetnames:
        h = [list(s[:45]) for s in degerli["NewOrder"].iter_rows(values_only=True, max_row=60)]
        g = lambda i, j: str(h[i][j] or "").strip() if i < len(h) and j < len(h[i]) else ""
        sonuc["metin"] = {
            "unvan": " ".join(g(4, 9).split()),
            "iletisim": "\n".join(" ".join(g(i, 11).split()) for i in range(1, 8) if g(i, 11)),
            "teklif_not": "\n".join(g(i, 9).lstrip("• ") for i in range(40, 45) if g(i, 9).startswith("•")),
            "banka": "\n".join(" · ".join(filter(None, (g(i, 14), g(i, 10)))) for i in range(48, 58)
                               if re.match(r"TR\d\d", g(i, 10)))}
        # Formun sağındaki alt alta kod listeleri (20. sütundan sonrası) hazır takımlardır
        for j in range(20, 45):
            kodlar = []
            for i in range(len(h) + 1):
                kod = kod_duzelt(_metin(h[i][j])) if i < len(h) and j < len(h[i]) else ""
                if kod:
                    kodlar.append(kod)
                elif kodlar:
                    sonuc["takim"].append(kodlar)
                    kodlar = []
    formullu.close()
    degerli.close()
    return sonuc


def _fiyat_yaz(db, f):
    if f["kur"]:
        fiyat.kur_yaz(db, f["kur"])
    if f["oran"]:
        fiyat.oran_yaz(db, f["oran"])
    for sira, (kod, k) in enumerate(f["kodlar"].items(), 1):
        db.execute("INSERT OR REPLACE INTO fiyat_kod (kod, ad, baz, carpan, dolar, tl, sira) VALUES (?,?,?,?,?,?,?)",
                   (kod, k["ad"], k["baz"], k["carpan"], k["dolar"], k["tl"], sira))
    db.executemany("INSERT OR REPLACE INTO liste_fiyat (kod, fiyat) VALUES (?,?)", f["liste"].items())
    return len(f["kodlar"]) + len(f["liste"])


def ice_aktar(db, dosya, fiyat_al=False):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            kitap = openpyxl.load_workbook(dosya, read_only=True, data_only=True)
            sayfalar = [[s[:30] for s in sayfa.iter_rows(values_only=True)] for sayfa in kitap.worksheets]
            kitap.close()
            fiyatlar = _fiyat_oku(dosya)
    except Exception:
        raise Hata("Dosya okunamadı. .xlsx veya .xlsm uzantılı bir Excel dosyası seçin.") from None

    ozet = dict(yeni_urun=0, guncel_urun=0, stok=0, yeni_musteri=0, personel=0, atlanan=0, cakisan=[], fiyat=0, takim=0)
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
        if fiyat_al and (fiyatlar["kodlar"] or fiyatlar["liste"]):
            bulundu = True
            ozet["fiyat"] = _fiyat_yaz(db, fiyatlar)
        ozet["takim"] = takim.excelden(db, fiyatlar["takim"])
        if fiyatlar["takim"]:
            db.execute("INSERT OR IGNORE INTO ayar VALUES ('takim_oto', '1')")
        for anahtar, deger in fiyatlar.get("metin", {}).items():
            if deger:  # programda yazılmış olanı ezme
                db.execute("INSERT OR IGNORE INTO ayar VALUES (?,?)", (anahtar, deger))
        if not bulundu:
            raise Hata("Dosyada 'Stok Kodu / Ürün Açıklaması' veya 'Firma Adı-Ünvanı' başlıkları bulunamadı.")
    return ozet


def bul():
    """Masaüstü, İndirilenler ve Belgeler'deki en yeni teklif Excel'i (bir alt klasöre kadar)."""
    ev, adaylar = Path.home(), {}
    kokler = [ayar.BASE, *(k / ad for k in (ev, *ev.glob("OneDrive*")) for ad in (
        "Desktop", "Masaüstü", "Downloads", "İndirilenler", "Documents", "Belgeler"))]
    for kok in kokler:
        for desen in ("*.xlsm", "*/*.xlsm"):
            try:
                for y in kok.glob(desen):
                    if not y.name.startswith("~$"):
                        adaylar[y.resolve()] = y.stat().st_mtime
            except OSError:
                continue
    for y in sorted(adaylar, key=adaylar.get, reverse=True)[:60]:
        try:
            with zipfile.ZipFile(y) as z:
                sayfalar = set(re.findall(r'<sheet [^>]*?name="([^"]+)"', z.read("xl/workbook.xml").decode("utf-8")))
        except (OSError, KeyError, ValueError, zipfile.BadZipFile):
            continue
        if {"NewOrder", "NewProduct", "NewCustomer"} <= sayfalar:
            return y
    return None


def otomatik(db):
    """Ürün veya fiyat hiç yoksa Excel'i kendisi bulup kartları açar. Yalnızca bir kez yapar."""
    var = lambda sorgu: db.execute(sorgu).fetchone() is not None
    if var("SELECT 1 FROM ayar WHERE anahtar = 'excel_oto'") or (
            var("SELECT 1 FROM urun") and var("SELECT 1 FROM fiyat_kod")):
        return _otomatik_takim(db)
    yol = bul()
    if not yol:
        return None
    try:
        veri = yol.read_bytes()  # Excel'de açık olsa da okunabilir
        if var("SELECT 1 FROM urun"):
            yedekle("excel-oncesi.db")
        o = ice_aktar(db, BytesIO(veri), True)
    except (OSError, Hata) as e:
        logging.getLogger("istakip").warning("Excel kendiliğinden aktarılamadı (%s): %s", yol.name, e)
        return None
    with islem(db):
        db.execute("INSERT OR REPLACE INTO ayar VALUES ('excel_oto', ?)", (
            f"{simdi()}|{yol.name} dosyasından {o['yeni_urun'] + o['guncel_urun']} stok kartı, "
            f"{db.execute('SELECT COUNT(*) FROM musteri').fetchone()[0]} müşteri kartı, {o['fiyat']} fiyat ve {o['takim']} takım alındı."
            + (f" Aynı kodu taşıdığı için alınmayan ürün: {', '.join(o['cakisan'][:10])}." if o["cakisan"] else ""),))
    return o


def _otomatik_takim(db):
    """Takımlar bölümü gelmeden önce aktarım yapmış kurulumlarda yalnızca takımları alır (bir kez)."""
    if db.execute("SELECT 1 FROM ayar WHERE anahtar = 'takim_oto' UNION SELECT 1 FROM takim").fetchone():
        return None
    yol = bul()
    if not yol:
        return None
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            listeler = _fiyat_oku(BytesIO(yol.read_bytes()))["takim"]
    except Exception as e:
        logging.getLogger("istakip").warning("Takımlar okunamadı (%s): %s", yol.name, e)
        return None
    with islem(db):
        n = takim.excelden(db, listeler)
        db.execute("INSERT OR IGNORE INTO ayar VALUES ('takim_oto', '1')")
    return dict(takim=n) if n else None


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
    endeks = kod_duzelt(_metin(r.get("fiyat endeksi"))) or (u["endeks"] if u else "")
    boy = al("boy (mm)")
    boy = int(boy) if boy else (u["boy"] if u else None)
    if u:
        birim, bm = birim or u["birim"], bm if r.get("birim/adet") not in (None, "") else u["birim_miktar"]
        db.execute("UPDATE urun SET ad=?, birim=?, birim_miktar=?, kritik=?, raf=?, arama=?, endeks=?, boy=? "
                   "WHERE id=?", (ad, birim, bm, kritik, raf, sade(f"{kod} {ad} {raf}"), endeks, boy, u["id"]))
        uid, eski = u["id"], u["mevcut"]
        ozet["guncel_urun"] += 1
    else:
        uid = db.execute("INSERT INTO urun (kod, ad, birim, birim_miktar, kritik, raf, arama, endeks, boy) "
                         "VALUES (?,?,?,?,?,?,?,?,?)",
                         (kod, ad, birim or "ad", bm, kritik, raf, sade(f"{kod} {ad} {raf}"), endeks, boy)).lastrowid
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
    for u in db.execute("SELECT kod, ad, birim_miktar, birim, raf, mevcut, kritik, endeks, boy FROM stok ORDER BY kod"):
        s.append(list(u))
        for h in s[s.max_row]:
            if isinstance(h.value, str):
                h.data_type = "s"  # '=' ile başlayan metin formül olmasın
    for sutun, en in zip("ABCDEFGHI", (22, 46, 12, 8, 14, 14, 14, 16, 10)):
        s.column_dimensions[sutun].width = en
    s.freeze_panes = "A2"
    cikti = BytesIO()
    kitap.save(cikti)
    cikti.seek(0)
    return cikti


def fatura(teklif):
    """Muhasebe programına aktarılan tablo; kod dönüşümü eski Excel'deki 'Sayfa2' ile aynıdır."""
    kitap = openpyxl.Workbook()
    s = kitap.active
    s.append(["STOK KODU", "STOK ADI", "MİKTAR", "Birim Fiyat (TL)", "KDV (%)", "Tevkifat kodu"])
    for k in teklif["kalemler"]:
        kod = {"SL": "DL", "SU": "DN", "SK": "DK", "SY": "DY"}.get(k["kod"][:2], k["kod"][1:])
        s.append([kod, k["ad"], float(fiyat.d(k["adet"]) * fiyat.d(k["birim_miktar"])), k["birim_fiyat"], 20,
                  627 if teklif["tevkifat"] and k["tevkifatli"] else None])
        for h in s[s.max_row][:2]:
            h.data_type = "s"
    cikti = BytesIO()
    kitap.save(cikti)
    cikti.seek(0)
    return cikti
