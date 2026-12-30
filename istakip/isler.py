"""Stok ve iş emri kuralları.

Stok kuralı: iş emri açılınca ürünler *ayrılır* (kullanılabilir stok düşer);
iş "Hazır" olunca fiilen stoktan düşülür; geri alınır/iptal edilirse iade edilir.

Konum: 0 = Bekliyor, 1..n = üretim aşamaları, n+1 = Hazır, n+2 = Teslim edildi.
"""
from datetime import date, datetime

from .db import Hata, islem, kod_duzelt, sade, sayi, simdi

DURUM = {"bekliyor": "Bekliyor", "uretimde": "Üretimde", "hazir": "Hazır",
         "teslim": "Teslim edildi", "iptal": "İptal"}


# ---------- stok ----------
def hareket(db, urun_id, miktar, tur, aciklama="", is_id=None):
    if not miktar and tur != "sayim":
        return
    r = db.execute("UPDATE urun SET mevcut = ROUND(mevcut + ?, 4) WHERE id = ? RETURNING mevcut",
                   (miktar, urun_id)).fetchone()
    if not r:
        raise Hata("Ürün bulunamadı.")
    db.execute("INSERT INTO stok_hareket (urun_id, zaman, tur, miktar, sonrasi, aciklama, is_id) "
               "VALUES (?,?,?,?,?,?,?)", (urun_id, simdi(), tur, miktar, r[0], aciklama, is_id))


def sayim(db, urun_id, yeni, aciklama=""):
    r = db.execute("SELECT mevcut FROM urun WHERE id = ?", (urun_id,)).fetchone()
    if not r:
        raise Hata("Ürün bulunamadı.")
    hareket(db, urun_id, round(yeni - r[0], 4), "sayim", aciklama)


def stok_isle(db, urun_id, tur, miktar, aciklama=""):
    miktar = sayi(miktar, "Miktar")
    if miktar < 0 or (miktar == 0 and tur != "sayim"):
        raise Hata("Miktar sıfırdan büyük olmalı.")
    with islem(db):
        if tur == "sayim":
            sayim(db, urun_id, miktar, aciklama)
        elif tur in ("giris", "cikis"):
            hareket(db, urun_id, miktar if tur == "giris" else -miktar, tur, aciklama)
        else:
            raise Hata("Geçersiz işlem.")


def urun_kaydet(db, f, urun_id=None):
    kod, ad = kod_duzelt(f.get("kod")), " ".join((f.get("ad") or "").split())
    if not kod or not ad:
        raise Hata("Stok kodu ve ürün adı gerekli.")
    birim = (f.get("birim") or "ad").strip()[:12]
    bm, kritik = sayi(f.get("birim_miktar"), "Birim/Adet", 1), sayi(f.get("kritik"), "Kritik seviye", 0)
    if bm <= 0 or kritik < 0:
        raise Hata("Birim/Adet sıfırdan büyük, kritik seviye sıfır veya büyük olmalı.")
    raf = (f.get("raf") or "").strip()[:40]
    alan = (kod, ad, birim, bm, kritik, raf, sade(f"{kod} {ad} {raf}"))
    with islem(db):
        var = db.execute("SELECT id, aktif FROM urun WHERE kod = ?", (kod,)).fetchone()
        if var and var["id"] != urun_id and var["aktif"]:
            raise Hata(f"{kod} kodlu ürün zaten var.")
        if var and var["id"] != urun_id and urun_id:
            raise Hata(f"{kod} kodu silinmiş bir üründe kullanılıyor.")
        if var and not urun_id:
            urun_id = var["id"]  # silinmiş ürün geri açılıyor
        if urun_id:
            db.execute("UPDATE urun SET kod=?, ad=?, birim=?, birim_miktar=?, kritik=?, raf=?, "
                       "arama=?, aktif=1 WHERE id=?", (*alan, urun_id))
        else:
            urun_id = db.execute("INSERT INTO urun (kod, ad, birim, birim_miktar, kritik, raf, arama) "
                                 "VALUES (?,?,?,?,?,?,?)", alan).lastrowid
            ilk = sayi(f.get("mevcut"), "Mevcut stok", 0)
            if ilk < 0:
                raise Hata("Mevcut stok eksi olamaz.")
            if ilk:
                sayim(db, urun_id, ilk, "Açılış stoku")
    return urun_id


def urun_sil(db, urun_id):
    with islem(db):
        if db.execute("SELECT 1 FROM is_kalem k JOIN is_emri i ON i.id = k.is_id WHERE k.urun_id = ? "
                      "AND i.durum IN ('bekliyor','uretimde')", (urun_id,)).fetchone():
            raise Hata("Bu ürün açık bir iş emrinde kullanılıyor.")
        db.execute("UPDATE urun SET aktif = 0 WHERE id = ?", (urun_id,))


# ---------- iş emri ----------
def is_oku(db, is_id):
    i = db.execute("SELECT * FROM is_emri WHERE id = ?", (is_id,)).fetchone()
    return zengin(db, [i])[0] if i else None


def zengin(db, satirlar):
    """İş emirlerine aşama, kalem ve ilerleme bilgilerini ekler."""
    isler = [dict(s) for s in satirlar]
    harita = {i["id"]: i for i in isler}
    for i in isler:
        i["asamalar"], i["kalemler"] = [], []
    idler = list(harita)
    for b in range(0, len(idler), 500):
        grup = idler[b:b + 500]
        soru = ",".join("?" * len(grup))
        for a in db.execute(f"SELECT * FROM is_asama WHERE is_id IN ({soru}) ORDER BY sira", grup):
            harita[a["is_id"]]["asamalar"].append(dict(a))
        for k in db.execute(
                "SELECT k.*, s.kullanilabilir, s.mevcut, s.raf FROM is_kalem k "
                f"LEFT JOIN stok s ON s.id = k.urun_id WHERE k.is_id IN ({soru}) ORDER BY k.id", grup):
            harita[k["is_id"]]["kalemler"].append(dict(k))
    bugun = date.today().isoformat()
    for i in isler:
        n, k = len(i["asamalar"]), i["konum"]
        i["durum_ad"] = i["asamalar"][k - 1]["ad"] if i["durum"] == "uretimde" else DURUM[i["durum"]]
        i["acik"] = i["durum"] in ("bekliyor", "uretimde")
        i["yuzde"] = 100 if k > n else round(100 * max(k - 0.5, 0) / (n + 1))
        i["gecikti"] = bool(i["acik"] and i["termin"] and i["termin"] < bugun)
        i["eksik"] = i["acik"] and any(x["urun_id"] and (x["kullanilabilir"] or 0) < 0 for x in i["kalemler"])
        i["ileri_ad"] = None
        if i["durum"] != "iptal" and k < n + 2:
            i["ileri_ad"] = i["asamalar"][k]["ad"] if k < n else ("Hazır" if k == n else "Teslim et")
    return isler


def listele(db, kosul="1", p=(), sinir=300):
    return zengin(db, db.execute(
        f"SELECT * FROM is_emri WHERE {kosul} ORDER BY acil DESC, termin = '', termin, id LIMIT ?",
        (*p, sinir)))


def _gecmis(db, is_id, metin):
    db.execute("INSERT INTO is_gecmis (is_id, zaman, metin) VALUES (?,?,?)", (is_id, simdi(), metin))


def _kalemler(db, f):
    sonuc = []
    alanlar = [f.getlist(a) for a in ("urun_id", "kalem_ad", "adet", "aciklama")]
    if len({len(a) for a in alanlar}) != 1:
        raise Hata("Ürün satırları okunamadı, sayfayı yenileyin.")
    for uid, ad, adet, aciklama in zip(*alanlar):
        ad = " ".join(ad.split())
        if not uid and not ad:
            continue
        adet = sayi(adet, f"{ad} için adet")
        if adet <= 0:
            raise Hata(f"{ad} için adet sıfırdan büyük olmalı.")
        u = None
        if uid:
            u = db.execute("SELECT * FROM urun WHERE id = ?", (uid,)).fetchone()
            if not u:
                raise Hata(f"{ad} stokta bulunamadı.")
        sonuc.append((u["id"], u["kod"], u["ad"], adet, u["birim"], u["birim_miktar"], aciklama.strip())
                     if u else (None, "", ad, adet, "ad", 1, aciklama.strip()))
    if not sonuc:
        raise Hata("En az bir ürün satırı ekleyin.")
    return sonuc


def is_kaydet(db, f, is_id=None):
    musteri = " ".join((f.get("musteri") or "").split())
    if not musteri:
        raise Hata("Müşteri adı gerekli.")
    termin = (f.get("termin") or "").strip()
    if termin:
        try:
            termin = datetime.strptime(termin, "%Y-%m-%d").date().isoformat()
        except ValueError:
            raise Hata("Termin tarihi geçerli değil.") from None
    al = lambda a: " ".join((f.get(a) or "").split())
    yetkili, telefon, sorumlu = al("yetkili"), al("telefon"), al("sorumlu")
    kalemler = _kalemler(db, f)
    asamalar = list(dict.fromkeys(a.strip() for a in f.getlist("asama") if a.strip()))
    with islem(db):
        if is_id:
            i = db.execute("SELECT * FROM is_emri WHERE id = ?", (is_id,)).fetchone()
            if not i or i["durum"] not in ("bekliyor", "uretimde"):
                raise Hata("Yalnızca bekleyen veya üretimdeki iş emirleri düzenlenebilir.")
            no = i["no"]
        else:
            onek = f"IE-{date.today().year}-"
            son = db.execute("SELECT MAX(CAST(SUBSTR(no, ?) AS INTEGER)) FROM is_emri WHERE no LIKE ?",
                             (len(onek) + 1, onek + "%")).fetchone()[0] or 0
            no = f"{onek}{son + 1:04d}"
        alan = (musteri, yetkili, telefon, sorumlu, termin, 1 if f.get("acil") else 0,
                (f.get("notlar") or "").strip(),
                sade(" ".join([no, musteri, yetkili, sorumlu, *(f"{k[1]} {k[2]}" for k in kalemler)])))
        if is_id:
            db.execute("UPDATE is_emri SET musteri=?, yetkili=?, telefon=?, sorumlu=?, termin=?, acil=?, "
                       "notlar=?, arama=? WHERE id=?", (*alan, is_id))
            db.execute("DELETE FROM is_kalem WHERE is_id = ?", (is_id,))
            _gecmis(db, is_id, "Düzenlendi")
        else:
            is_id = db.execute(
                "INSERT INTO is_emri (musteri, yetkili, telefon, sorumlu, termin, acil, notlar, arama, no, "
                "olusturma) VALUES (?,?,?,?,?,?,?,?,?,?)", (*alan, no, simdi())).lastrowid
            _gecmis(db, is_id, "İş emri açıldı")
        db.executemany("INSERT INTO is_kalem (is_id, urun_id, kod, ad, adet, birim, birim_miktar, aciklama) "
                       "VALUES (?,?,?,?,?,?,?,?)", [(is_id, *k) for k in kalemler])
        # Aşama planı yalnızca üretim başlamadan değişebilir
        if db.execute("SELECT konum FROM is_emri WHERE id = ?", (is_id,)).fetchone()[0] == 0:
            db.execute("DELETE FROM is_asama WHERE is_id = ?", (is_id,))
            db.executemany("INSERT INTO is_asama (is_id, ad, sira) VALUES (?,?,?)",
                           [(is_id, a, s) for s, a in enumerate(asamalar, 1)])
        musteri_ekle(db, musteri, yetkili=yetkili, telefon=telefon)
        if sorumlu:
            db.execute("INSERT OR IGNORE INTO personel (ad) VALUES (?)", (sorumlu,))
    return is_id


def _stok_uygula(db, i, dus):
    if bool(i["stok_dusuldu"]) == dus:
        return
    for k in db.execute("SELECT urun_id, SUM(adet) AS adet FROM is_kalem WHERE is_id = ? AND urun_id "
                        "IS NOT NULL GROUP BY urun_id", (i["id"],)).fetchall():
        hareket(db, k["urun_id"], -k["adet"] if dus else k["adet"], "isemri",
                f"{i['no']} {'hazır' if dus else 'geri alındı'}", i["id"])
    db.execute("UPDATE is_emri SET stok_dusuldu = ? WHERE id = ?", (int(dus), i["id"]))


def asama_git(db, is_id, hedef, beklenen=None):
    with islem(db):
        i = db.execute("SELECT * FROM is_emri WHERE id = ?", (is_id,)).fetchone()
        if not i:
            raise Hata("İş emri bulunamadı.")
        if i["durum"] == "iptal":
            raise Hata("İptal edilmiş iş emri ilerletilemez.")
        if beklenen is not None and i["konum"] != beklenen:
            raise Hata(f"{i['no']} bu sırada başka biri tarafından güncellendi. Son durumu kontrol edin.")
        asamalar = [a["ad"] for a in
                    db.execute("SELECT ad FROM is_asama WHERE is_id = ? ORDER BY sira", (is_id,))]
        n = len(asamalar)
        if not 0 <= hedef <= n + 2:
            raise Hata("Geçersiz aşama.")
        if hedef == i["konum"]:
            return
        durum = ("bekliyor" if hedef == 0 else "uretimde" if hedef <= n else
                 "hazir" if hedef == n + 1 else "teslim")
        z = simdi()
        _stok_uygula(db, i, hedef > n)
        db.execute("UPDATE is_asama SET basladi = COALESCE(basladi, ?), bitti = COALESCE(bitti, ?) "
                   "WHERE is_id = ? AND sira < ?", (z, z, is_id, hedef))
        db.execute("UPDATE is_asama SET basladi = ?, bitti = NULL WHERE is_id = ? AND sira = ?",
                   (z, is_id, hedef))
        db.execute("UPDATE is_asama SET basladi = NULL, bitti = NULL WHERE is_id = ? AND sira > ?",
                   (is_id, hedef))
        db.execute("UPDATE is_emri SET konum = ?, durum = ?, "
                   "hazir_tarih = CASE WHEN ? THEN COALESCE(hazir_tarih, ?) END, "
                   "teslim_tarih = CASE WHEN ? THEN ? END WHERE id = ?",
                   (hedef, durum, hedef > n, z, hedef > n + 1, z, is_id))
        ad = asamalar[hedef - 1] if durum == "uretimde" else DURUM[durum]
        _gecmis(db, is_id, f"{ad}{' aşamasına geri alındı' if hedef < i['konum'] else ''}")


def iptal(db, is_id):
    with islem(db):
        i = db.execute("SELECT * FROM is_emri WHERE id = ?", (is_id,)).fetchone()
        if not i or i["durum"] in ("iptal", "teslim"):
            raise Hata("Bu iş emri iptal edilemez.")
        _stok_uygula(db, i, False)
        db.execute("UPDATE is_emri SET durum = 'iptal', hazir_tarih = NULL WHERE id = ?", (is_id,))
        _gecmis(db, is_id, "İptal edildi")


def yeniden_ac(db, is_id):
    with islem(db):
        if not db.execute("UPDATE is_emri SET durum='bekliyor', konum=0 WHERE id=? AND durum='iptal'",
                          (is_id,)).rowcount:
            raise Hata("Yalnızca iptal edilmiş iş emri yeniden açılabilir.")
        db.execute("UPDATE is_asama SET basladi = NULL, bitti = NULL WHERE is_id = ?", (is_id,))
        _gecmis(db, is_id, "Yeniden açıldı")


# ---------- müşteri ----------
def musteri_ekle(db, ad, adres="", yetkili="", telefon=""):
    """Yoksa ekler, varsa yalnızca boş alanlarını tamamlar. Yeni eklendiyse True döner."""
    ad, anahtar = " ".join(ad.split()), sade(ad)
    if not anahtar:
        return False
    var = db.execute("SELECT id FROM musteri WHERE anahtar = ?", (anahtar,)).fetchone()
    if var:
        db.execute("UPDATE musteri SET adres = CASE adres WHEN '' THEN ? ELSE adres END, "
                   "yetkili = CASE yetkili WHEN '' THEN ? ELSE yetkili END, "
                   "telefon = CASE telefon WHEN '' THEN ? ELSE telefon END WHERE id = ?",
                   (adres, yetkili, telefon, var["id"]))
        return False
    db.execute("INSERT INTO musteri (ad, adres, yetkili, telefon, arama, anahtar) VALUES (?,?,?,?,?,?)",
               (ad, adres, yetkili, telefon, sade(f"{ad} {yetkili}"), anahtar))
    return True
