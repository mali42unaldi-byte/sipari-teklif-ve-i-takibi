"""Fiyat hesabı (eski Excel'deki formüllerin karşılığı).

Dolar endeksli ürün : (baz × çarpan + dolar) × kur + TL eki; her vade bir öncekinin üstüne % ekler.
Profil / boru listesi: TL liste fiyatından, seçilen vadenin iskontosu düşülür.
Birim fiyat (kg veya metre başına) kuruşa YUKARI yuvarlanır.
"""
import json
from decimal import ROUND_HALF_UP, ROUND_UP, Context, Decimal

from .db import Hata, islem, kod_duzelt, sayi, simdi

ODEME = ["Peşin", "30 Gün", "60 Gün", "90 Gün", "120 Gün"]
KDV = Decimal("0.20")
ORAN_BOS = {"profil": [0] * 5, "sdm": [0] * 5, "vade": [0] * 5}
KURUS = Decimal("0.01")
_ON_BES = Context(prec=15)


def d(x):
    return x if isinstance(x, Decimal) else Decimal(repr(x) if isinstance(x, float) else str(x or 0))


def yukari(x):
    # Excel gibi 15 anlamlı basamaktan sonrasını yok say
    return _ON_BES.plus(x).quantize(KURUS, ROUND_UP)


def kurus(x):
    return d(x).quantize(KURUS, ROUND_HALF_UP)


class Fiyatlar:
    """Güncel fiyat tablolarının bir kopyası."""

    def __init__(self, db):
        a = dict(db.execute("SELECT anahtar, deger FROM ayar WHERE anahtar IN ('kur','oranlar','kur_zaman')"))
        self.kur, self.kur_zaman = d(a.get("kur", 0)), a.get("kur_zaman", "")
        self.oran = {**ORAN_BOS, **json.loads(a.get("oranlar", "{}"))}
        self.kodlar = {r["kod"]: dict(r) for r in db.execute("SELECT * FROM fiyat_kod ORDER BY sira, kod")}
        self.liste = dict(db.execute("SELECT kod, fiyat FROM liste_fiyat"))

    def kod_tl(self, kod, _yol=()):
        """Fiyat kodunun peşin TL karşılığı; tanımsızsa None."""
        k = self.kodlar.get(kod)
        if not k or kod in _yol:
            return None
        baz = Decimal(0)
        if k["baz"]:
            baz = self.kod_tl(k["baz"], (*_yol, kod))
            if baz is None:
                return None
        return baz * d(k["carpan"]) + d(k["dolar"]) * self.kur + d(k["tl"])

    def birim(self, endeks, odeme=0):
        """Birim (kg/m) başına satış fiyatı; hesaplanamıyorsa None."""
        if not endeks:
            return None
        grup = "sdm" if endeks.startswith("SDM") else "profil" if endeks[:2] in ("SP", "SB") else None
        if grup and endeks in self.liste:
            f = d(self.liste[endeks]) * (1 - d(self.oran[grup][odeme]) / 100)
        else:
            f = self.kod_tl(endeks)
            if f is None:
                return None
            for v in self.oran["vade"][:odeme + 1]:
                f *= 1 + d(v) / 100
        return yukari(f) if f > 0 else None

    def hepsi(self, endeks):
        return [None if f is None else float(f) for f in (self.birim(endeks, o) for o in range(5))]


def satir_toplam(k):
    return d(k["adet"]) * d(k["birim_miktar"]) * d(k["birim_fiyat"])


def toplam(kalemler, iskonto=0, tevkifat=0):
    """Excel ile aynı: tevkifat, satır toplamlarının KDV'sinin yarısıdır (iskontodan önce)."""
    ara = sum((satir_toplam(k) for k in kalemler), Decimal(0))
    net = ara - d(iskonto)
    kdv = net * KDV
    tev = sum((satir_toplam(k) for k in kalemler if k["tevkifatli"]), Decimal(0)) * KDV / 2 if tevkifat else Decimal(0)
    return {a: kurus(x) for a, x in dict(ara=ara, iskonto=d(iskonto), net=net, kdv=kdv, tevkifat=tev,
                                         genel=net + kdv - tev).items()}


# ---------- değişiklik ----------
def ayar_yaz(db, anahtar, deger):
    db.execute("INSERT OR REPLACE INTO ayar VALUES (?,?)", (anahtar, str(deger)))


def kur_yaz(db, kur):
    kur = sayi(kur, "Dolar kuru")
    if kur <= 0:
        raise Hata("Dolar kuru sıfırdan büyük olmalı.")
    ayar_yaz(db, "kur", kur)
    ayar_yaz(db, "kur_zaman", simdi())


def oran_yaz(db, oranlar):
    for ad, liste in oranlar.items():
        if ad not in ORAN_BOS or len(liste) != 5 or not all(0 <= x < 100 for x in liste):
            raise Hata("Oranlar 0 ile 100 arasında olmalı.")
    ayar_yaz(db, "oranlar", json.dumps(oranlar))


def kod_kaydet(db, f, eski=None):
    kod, ad = kod_duzelt(f.get("kod")), " ".join((f.get("ad") or "").split())
    baz = kod_duzelt(f.get("baz")) or None
    if not kod or not ad:
        raise Hata("Fiyat kodu ve tanımı gerekli.")
    alan = (ad, baz, sayi(f.get("carpan"), "Çarpan", 1), sayi(f.get("dolar"), "Dolar fiyatı", 0),
            sayi(f.get("tl"), "TL eki", 0))
    with islem(db):
        if eski is None:
            if db.execute("SELECT 1 FROM fiyat_kod WHERE kod = ?", (kod,)).fetchone():
                raise Hata(f"{kod} kodu zaten var.")
            db.execute("INSERT INTO fiyat_kod (ad, baz, carpan, dolar, tl, kod, sira) VALUES (?,?,?,?,?,?, "
                       "(SELECT COALESCE(MAX(sira),0)+1 FROM fiyat_kod))", (*alan, kod))
        else:
            kod = eski
            db.execute("UPDATE fiyat_kod SET ad=?, baz=?, carpan=?, dolar=?, tl=? WHERE kod=?", (*alan, kod))
        if Fiyatlar(db).kod_tl(kod) is None:
            raise Hata("Baz fiyat kodu bulunamadı ya da kendisine geri dönüyor.")


def liste_zam(db, grup, yuzde):
    yuzde = sayi(yuzde, "Yüzde")
    if not -90 <= yuzde <= 500 or not yuzde:
        raise Hata("Yüzde -90 ile 500 arasında, sıfırdan farklı olmalı.")
    kosul = {"hepsi": "1", "SP": "kod LIKE 'SP%'", "SB": "kod LIKE 'SB%'", "SDM": "kod LIKE 'SDM%'"}.get(grup)
    if not kosul:
        raise Hata("Geçersiz grup.")
    with islem(db):
        return db.execute(f"UPDATE liste_fiyat SET fiyat = ROUND(fiyat * (1 + ? / 100.0), 2) WHERE {kosul}",
                          (yuzde,)).rowcount
