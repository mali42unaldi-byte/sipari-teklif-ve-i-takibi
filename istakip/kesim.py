"""Testere kesim ölçüleri. Yazım: 1500x2, 850x4  (mm × adet)"""
import re

from .db import Hata, bicim, sayi
from .grup import UZUN

BOY = 6000  # mm; ürünün kendi boyu yoksa
TESTERE = 3  # mm; her kesimde giden pay


def coz(metin):
    """'1500x2, 850x4' -> [(1500, 2), (850, 4)]"""
    metin = re.sub(r"\s*(?:mm)?\s*[x×*]\s*", "x", (metin or "").strip().lower())
    metin = re.sub(r"\bmm\b|(?<=\d)mm\b|\badet\b", "", metin)
    olculer = []
    for p in re.split(r"[,;+\s]+", metin):
        if not p:
            continue
        m = re.fullmatch(r"(\d{1,5})(?:x(\d{1,4}))?", p)
        if not m or not int(m[1]) or m[2] and not int(m[2]):
            raise Hata(f"Kesim ölçüsü anlaşılamadı: “{p}”. Örnek: 1500x2, 850x4 (mm x adet)")
        olculer.append((int(m[1]), int(m[2] or 1)))
    if sum(a for _, a in olculer) > 5000:
        raise Hata("Bir satırda en fazla 5000 parça kesilebilir.")
    return olculer


def yaz(olculer):
    return ", ".join(f"{b}x{a}" for b, a in olculer)


def olcu_bilgi(u):
    """Satırda ölçü nasıl yazılır: 'm' = boy (metre), 'sac' = en x boy (mm), '' = değişmez."""
    if not u or u["grup"] not in (*UZUN, "sac") or u["grup"] == "sac" and not (u["en"] and u["boy"]):
        return dict(tur="", boy=0, en=0, bm=0)
    return dict(tur="sac" if u["grup"] == "sac" else "m", boy=boy_mm(u), en=u["en"] or 0, bm=u["birim_miktar"])


def olcu_coz(metin, u, ad=""):
    """Satıra yazılan ölçü -> (düzgün yazımı, standart boya oranı)."""
    m = (metin or "").strip().lower().replace("mm", "").replace(" ", "").replace("*", "x").replace("×", "x")
    if not m:
        return "", 1
    b = olcu_bilgi(u)
    if not b["tur"]:
        raise Hata(f"{ad}: bu üründe boy ya da ölçü değiştirilemez.")
    if b["tur"] == "sac":
        p = re.fullmatch(r"(\d{2,5})x(\d{2,5})", m)
        if not p:
            raise Hata(f"{ad}: sac ölçüsünü en x boy (mm) yazın. Örnek: 1000x2000")
        return f"{int(p[1])}x{int(p[2])}", int(p[1]) * int(p[2]) / (b["en"] * b["boy"])
    x = sayi(m.removesuffix("mt").removesuffix("m"), f"{ad} için boy")
    mm = round(x if x > 100 else x * 1000)  # 5500 de 5,5 de olur
    if not 0 < mm <= 20000:
        raise Hata(f"{ad}: boy 0 ile 20 metre arasında olmalı.")
    return bicim(mm / 1000), mm / b["boy"]


def olcu_mm(olcu):
    """Kayıtlı boy ölçüsü mm; yoksa veya sac ölçüsüyse None."""
    return round(sayi(olcu) * 1000) if olcu and "x" not in olcu else None


def boy_mm(urun):
    """Metreyle satılanlarda bir adet = bir boydur; diğerlerinde tanımlı boy ya da 6 m."""
    if urun and urun["boy"]:
        return int(urun["boy"])
    if urun and urun["birim"] == "m" and urun["birim_miktar"] > 0:
        return round(urun["birim_miktar"] * 1000)
    return BOY


def plan(olculer, boy, testere=TESTERE):
    """Uzun parçadan başlayarak boylara yerleştirir: kaç boy gerekir, ne kadar artar."""
    boylar = []  # her boyun kalanı
    for uzunluk, adet in sorted(olculer, reverse=True):
        if uzunluk > boy:
            raise Hata(f"{uzunluk} mm parça {boy} mm boydan çıkmaz.")
        for _ in range(adet):
            for i, kalan in enumerate(boylar):
                if kalan >= uzunluk:
                    boylar[i] = max(0, kalan - uzunluk - testere)
                    break
            else:
                boylar.append(max(0, boy - uzunluk - testere))
    return dict(parca=sum(a for _, a in olculer), boy=len(boylar), artan=sum(boylar))
