"""Stok grupları ve ölçü bilgisi: kod, fiyat endeksi ve ürün adından çıkarılır, ürün kartında değiştirilebilir."""
import re

GRUP = {"profil": "Profil ve sanayi borusu", "sdm": "SDM boru", "kosebent": "Köşebent", "lama": "Lama ve silme",
        "npu": "NPU / NPI demir", "sac": "Siyah sac", "tarim": "Tarım makinesi parçaları", "hizmet": "İşçilik ve kesim"}
UZUN = ("profil", "sdm", "kosebent", "lama", "npu")  # boyu satırda değiştirilebilen gruplar
OZGUL = 7.86  # kg/dm³


def grup_bul(kod, endeks):
    kod, endeks = kod or "", endeks or ""
    if re.match(r"S[PB]", kod) or not kod.startswith("S") and re.match(r"SDM", endeks):
        return "sdm" if endeks.startswith("SDM") else "profil"
    for ad, e, k in (("hizmet", r"KSM|TSK|KBK|KPC|UZT", r"$^"), ("kosebent", r"KB\d", r"SK\d"), ("lama", r"LM\d", r"SL\d"),
                     ("npu", r"NP\d", r"S[UI]\d")):
        if re.match(e, endeks) or re.match(k, kod):
            return ad
    return "sac" if kod.startswith("SAC") else "tarim"


def grup_oku(metin, sade):
    """Excel'e yazılan grup adını anahtara çevirir."""
    m = sade(metin)
    return next((k for k, ad in GRUP.items() if m and (m == k or m == sade(ad))), None)


def ebat_bul(grup, ad, kilo=None):
    """'1500x3000x2,5 mm Sac' -> (en, boy, kalınlık) ; '... - 12 metre' -> (None, 12000, None)"""
    if grup == "sac":
        m = re.search(r"(\d{3,4})\s*x\s*(\d{3,5})\s*x\s*(\d+(?:[.,]\d+)?)", ad or "", re.I)
        e = (int(m[1]), int(m[2]), float(m[3].replace(",", "."))) if m else (None, None, None)
        # addaki ölçü karttaki kiloyu tutmuyorsa (yazım hatası) kullanma
        return e if m and (not kilo or 0.8 < sac_kilo(*e) / kilo < 1.25) else (None, None, None)
    if grup in UZUN:
        m = re.search(r"(\d{1,2}(?:[.,]\d+)?)\s*(?:metre|mt)\b", ad or "", re.I)
        return (None, round(float(m[1].replace(",", ".")) * 1000) or None, None) if m else (None, None, None)
    return None, None, None


def sac_kilo(en, boy, kalinlik, ozgul=OZGUL):
    return round(en * boy * kalinlik * ozgul / 1e6, 2)
