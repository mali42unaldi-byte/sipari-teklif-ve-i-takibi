"""Testere kesim ölçüleri. Yazım: 1500x2, 850x4  (mm × adet)"""
import re

from .db import Hata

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
