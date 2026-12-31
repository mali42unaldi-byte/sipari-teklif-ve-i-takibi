"""Hazır parça takımları: tek seçimle teklife veya iş emrine eklenir."""
from .db import Hata, islem, kod_duzelt, sade, sayi


def liste(db):
    return db.execute("SELECT t.*, (SELECT COUNT(*) FROM takim_kalem k JOIN stok s ON s.id = k.urun_id "
                      "WHERE k.takim_id = t.id) AS parca FROM takim t ORDER BY t.arama").fetchall()


def kalemler(db, tid):
    """Takımın parçaları; stoktan silinmiş ürünler gelmez."""
    return [dict(r) for r in db.execute(
        "SELECT s.id, s.kod, s.ad, s.kullanilabilir, s.birim, s.birim_miktar, s.boy, s.endeks, s.grup, s.en, k.adet "
        "FROM takim_kalem k JOIN stok s ON s.id = k.urun_id WHERE k.takim_id = ? ORDER BY k.id", (tid,))]


def _yaz(db, tid, ad, parcalar):
    if tid:
        db.execute("UPDATE takim SET ad = ?, arama = ? WHERE id = ?", (ad, sade(ad), tid))
        db.execute("DELETE FROM takim_kalem WHERE takim_id = ?", (tid,))
    else:
        tid = db.execute("INSERT INTO takim (ad, arama) VALUES (?,?)", (ad, sade(ad))).lastrowid
    db.executemany("INSERT INTO takim_kalem (takim_id, urun_id, adet) VALUES (?,?,?)",
                   [(tid, u, a) for u, a in parcalar])
    return tid


def kaydet(db, f, tid=None):
    ad = " ".join((f.get("ad") or "").split())
    if not ad:
        raise Hata("Takım adı gerekli.")
    alan = [f.getlist(a) for a in ("urun_id", "kod_giris", "kalem_ad", "adet")]
    if len({len(a) for a in alan}) != 1:
        raise Hata("Takım satırları okunamadı, sayfayı yenileyin.")
    parcalar = []
    for uid, kod, urun_ad, adet in zip(*alan):
        if not uid and not kod.strip() and not urun_ad.strip():
            continue
        u = db.execute("SELECT id, kod FROM stok WHERE id = ? OR (? = '' AND kod = ?)",
                       (uid or 0, uid, kod_duzelt(kod))).fetchone()
        if not u:
            raise Hata(f"{kod.strip() or urun_ad.strip()} stokta bulunamadı. Takıma yalnızca stok kartı olan ürün eklenir.")
        adet = sayi(adet, f"{u['kod']} için adet")
        if adet <= 0:
            raise Hata(f"{u['kod']} için adet sıfırdan büyük olmalı.")
        parcalar.append((u["id"], adet))
    if not parcalar:
        raise Hata("Takıma en az bir ürün ekleyin.")
    with islem(db):
        if db.execute("SELECT 1 FROM takim WHERE arama = ? AND id <> ?", (sade(ad), tid or 0)).fetchone():
            raise Hata("Bu adla bir takım zaten var.")
        return _yaz(db, tid, ad, parcalar)


def excelden(db, listeler):
    """Kod listelerini takıma çevirir; aynı adlı takım varsa dokunmaz. Açık bir işlem içinde çağrılır."""
    n = 0
    for kodlar in listeler:
        urunler = [u for k in kodlar if (u := db.execute(
            "SELECT id, kod, ad FROM urun WHERE aktif = 1 AND kod = ?", (k,)).fetchone())]
        if len(urunler) < 2 or urunler[0]["kod"] != kodlar[0]:
            continue  # ürün listesi değil
        ad = f"{urunler[0]['kod']} {urunler[0]['ad']}"
        if not db.execute("SELECT 1 FROM takim WHERE arama = ?", (sade(ad),)).fetchone():
            _yaz(db, None, ad, [(u["id"], 1) for u in urunler])
            n += 1
    return n
