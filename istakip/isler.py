"""Stok ve iş emri kuralları.

Stok kuralı: iş emri açılınca ürünler *ayrılır* (kullanılabilir stok düşer);
iş "Hazır" olunca fiilen stoktan düşülür; geri alınır/iptal edilirse iade edilir.

Konum: 0 = Bekliyor, 1..n = üretim aşamaları, n+1 = Hazır, n+2 = Teslim edildi.
"""
from datetime import date, datetime

from . import kesim
from .db import Hata, islem, kod_duzelt, sade, sayi, simdi
from .grup import GRUP, OZGUL, ebat_bul, grup_bul, sac_kilo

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


def toplu_sayim(db, f):
    """Listeden girilen mevcut ve kritik değerleri; yalnızca kullanıcının değiştirdiği kutular yazılır."""
    alan = [f.getlist(a) for a in ("id", "mevcut", "eski_mevcut", "kritik", "eski_kritik")]
    if len({len(a) for a in alan}) != 1:
        raise Hata("Satırlar okunamadı, sayfayı yenileyin.")
    n = 0
    with islem(db):
        for uid, mevcut, em, kritik, ek in zip(*alan):
            u = db.execute("SELECT kod FROM urun WHERE id = ? AND aktif = 1", (uid,)).fetchone()
            if not u or (mevcut.strip() == em and kritik.strip() == ek):
                continue
            if mevcut.strip() != em:
                yeni = sayi(mevcut, f"{u['kod']} için mevcut", 0)
                if yeni < 0:
                    raise Hata(f"{u['kod']}: mevcut stok eksi olamaz.")
                sayim(db, int(uid), yeni, "Toplu stok girişi")
            if kritik.strip() != ek:
                yeni = sayi(kritik, f"{u['kod']} için uyarı seviyesi", 0)
                if yeni < 0:
                    raise Hata(f"{u['kod']}: uyarı seviyesi eksi olamaz.")
                db.execute("UPDATE urun SET kritik = ? WHERE id = ?", (yeni, uid))
            n += 1
    return n


def urun_kaydet(db, f, urun_id=None):
    kod, ad = kod_duzelt(f.get("kod")), " ".join((f.get("ad") or "").split())
    if not kod or not ad:
        raise Hata("Stok kodu ve ürün adı gerekli.")
    birim = (f.get("birim") or "ad").strip()[:12]
    bm, kritik = sayi(f.get("birim_miktar"), "Birim/Adet", 1), sayi(f.get("kritik"), "Kritik seviye", 0)
    if bm <= 0 or kritik < 0:
        raise Hata("Birim/Adet sıfırdan büyük, kritik seviye sıfır veya büyük olmalı.")
    raf = (f.get("raf") or "").strip()[:40]
    boy = sayi(f.get("boy"), "Boy", 0)
    if not 0 <= boy <= 20000:
        raise Hata("Boy 0 ile 20000 mm arasında olmalı.")
    endeks = kod_duzelt(f.get("endeks"))
    grup = f.get("grup") if f.get("grup") in GRUP else grup_bul(kod, endeks)
    ebat = ebat_bul(grup, ad, bm if (f.get("birim_miktar") or "").strip() else None)
    en, kalinlik = (sayi(f.get(a), ad_, 0) or e if grup == "sac" else None
                    for a, ad_, e in (("en", "En", ebat[0]), ("kalinlik", "Kalınlık", ebat[2])))
    boy = boy or ebat[1]
    if (en or 0) < 0 or (kalinlik or 0) < 0:
        raise Hata("En ve kalınlık eksi olamaz.")
    if grup == "sac" and en and boy and kalinlik and not (f.get("birim_miktar") or "").strip():
        o = db.execute("SELECT deger FROM ayar WHERE anahtar = 'ozgul'").fetchone()
        birim, bm = "kg", sac_kilo(en, boy, kalinlik, float(o[0]) if o else OZGUL)
    alan = (kod, ad, birim, bm, kritik, raf, sade(f"{kod} {ad} {raf}"), endeks, int(boy or 0) or None, grup, en, kalinlik)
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
                       "arama=?, endeks=?, boy=?, grup=?, en=?, kalinlik=?, aktif=1 WHERE id=?", (*alan, urun_id))
        else:
            urun_id = db.execute("INSERT INTO urun (kod, ad, birim, birim_miktar, kritik, raf, arama, endeks, boy, grup, "
                                 "en, kalinlik) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", alan).lastrowid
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


def eksikler(db):
    """Stoğu açık işlere sırayla dağıtır (önce acil, sonra eski iş). {kalem_id: eksik adet}"""
    sonuc, kalan = {}, {}
    for k in db.execute(
            "SELECT k.id, k.urun_id, COALESCE(k.stok_adet, k.adet) AS adet, s.mevcut FROM is_kalem k JOIN is_emri i ON i.id = k.is_id "
            "JOIN stok s ON s.id = k.urun_id WHERE i.durum IN ('bekliyor','uretimde') "
            "AND s.kullanilabilir < 0 ORDER BY i.acil DESC, i.id, k.id"):
        var = kalan.setdefault(k["urun_id"], max(k["mevcut"], 0))
        eksik = round(max(k["adet"] - var, 0), 4)
        kalan[k["urun_id"]] = max(var - k["adet"], 0)
        if eksik:
            sonuc[k["id"]] = eksik
    return sonuc


def tedarik_ac(db, urun_id, f):
    miktar = sayi(f.get("miktar"), "Miktar")
    if miktar <= 0:
        raise Hata("Miktar sıfırdan büyük olmalı.")
    beklenen = (f.get("beklenen") or "").strip()
    if beklenen:
        try:
            datetime.strptime(beklenen, "%Y-%m-%d")
        except ValueError:
            raise Hata("Beklenen tarih geçerli değil.") from None
    with islem(db):
        if not db.execute("SELECT 1 FROM stok WHERE id = ?", (urun_id,)).fetchone():
            raise Hata("Ürün bulunamadı.")
        db.execute("INSERT INTO tedarik (urun_id, miktar, tedarikci, beklenen, olusturma) VALUES (?,?,?,?,?)",
                   (urun_id, miktar, (f.get("tedarikci") or "").strip()[:80], beklenen, simdi()))


def tedarik_geldi(db, tedarik_id, miktar):
    miktar = sayi(miktar, "Gelen miktar")
    if miktar <= 0:
        raise Hata("Gelen miktar sıfırdan büyük olmalı.")
    with islem(db):
        t = db.execute("SELECT * FROM tedarik WHERE id = ? AND geldi IS NULL", (tedarik_id,)).fetchone()
        if not t:
            raise Hata("Bu sipariş zaten teslim alınmış veya silinmiş.")
        hareket(db, t["urun_id"], miktar, "giris", " · ".join(filter(None, ("Tedarik", t["tedarikci"]))))
        if miktar < t["miktar"]:  # kalanı yolda beklemeye devam eder
            db.execute("UPDATE tedarik SET miktar = ROUND(miktar - ?, 4) WHERE id = ?", (miktar, tedarik_id))
        else:
            db.execute("UPDATE tedarik SET geldi = ? WHERE id = ?", (simdi(), tedarik_id))


def zengin(db, satirlar):
    """İş emirlerine aşama, kalem ve ilerleme bilgilerini ekler."""
    isler = [dict(s) for s in satirlar]
    harita = {i["id"]: i for i in isler}
    for i in isler:
        i["asamalar"], i["kalemler"] = [], []
    idler, eksik = list(harita), eksikler(db) if isler else {}
    for b in range(0, len(idler), 500):
        grup = idler[b:b + 500]
        soru = ",".join("?" * len(grup))
        for a in db.execute(f"SELECT * FROM is_asama WHERE is_id IN ({soru}) ORDER BY sira", grup):
            harita[a["is_id"]]["asamalar"].append(dict(a))
        for k in db.execute(
                "SELECT k.*, s.kullanilabilir, s.mevcut, s.raf, s.boy AS urun_boy FROM is_kalem k "
                f"LEFT JOIN stok s ON s.id = k.urun_id WHERE k.is_id IN ({soru}) ORDER BY k.id", grup):
            k = dict(k)
            k["eksik"] = eksik.get(k["id"], 0)
            k["olculer"] = kesim.coz(k["kesim"])
            if k["olculer"]:
                k["plan"] = kesim.plan(k["olculer"], max(kesim.boy_mm(
                    dict(boy=kesim.olcu_mm(k["olcu"]) or k["urun_boy"], birim=k["birim"], birim_miktar=k["birim_miktar"])),
                    max(b for b, _ in k["olculer"])))
            harita[k["is_id"]]["kalemler"].append(k)
    bugun = date.today().isoformat()
    for i in isler:
        n, k = len(i["asamalar"]), i["konum"]
        i["durum_ad"] = i["asamalar"][k - 1]["ad"] if i["durum"] == "uretimde" else DURUM[i["durum"]]
        i["acik"] = i["durum"] in ("bekliyor", "uretimde")
        i["yuzde"] = 100 if k > n else round(100 * max(k - 0.5, 0) / (n + 1))
        i["gecikti"] = bool(i["acik"] and i["termin"] and i["termin"] < bugun)
        i["eksik"] = any(x["eksik"] for x in i["kalemler"])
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


KALEM = ("urun_id", "kalem_ad", "adet", "birim_miktar", "birim", "aciklama", "kesim", "olcu")


def kalem_formu(f):
    alan = [f.getlist(a) for a in KALEM]
    if not alan[-1]:  # güncellemeden önce açılmış sayfa
        alan[-1] = [""] * len(alan[0])
    if len({len(a) for a in alan}) != 1:
        raise Hata("Ürün satırları okunamadı, sayfayı yenileyin.")
    return [dict(zip(KALEM, s)) for s in zip(*alan)]


def _kalemler(db, f):
    sonuc = []
    for k in kalem_formu(f):
        ad = " ".join(k["kalem_ad"].split())
        if not k["urun_id"] and not ad:
            continue
        adet = sayi(k["adet"], f"{ad} için adet")
        if adet <= 0:
            raise Hata(f"{ad} için adet sıfırdan büyük olmalı.")
        u = None
        if k["urun_id"]:
            u = db.execute("SELECT * FROM urun WHERE id = ?", (k["urun_id"],)).fetchone()
            if not u:
                raise Hata(f"{ad} stokta bulunamadı.")
        bm = sayi(k["birim_miktar"], f"{ad} için birim/adet", u["birim_miktar"] if u else 1)
        if bm <= 0:
            raise Hata(f"{ad} için birim/adet sıfırdan büyük olmalı.")
        ebat, oran = kesim.olcu_coz(k["olcu"], u, ad)
        if oran != 1 and not k["birim_miktar"].strip():
            bm = round(bm * oran, 4)
        olcu = kesim.coz(k["kesim"])
        if olcu:
            kesim.plan(olcu, kesim.olcu_mm(ebat) or kesim.boy_mm(u))  # boydan uzun parçayı yakala
        sonuc.append((u["id"] if u else None, u["kod"] if u else "", ad or u["ad"], adet,
                      k["birim"].strip()[:12] or (u["birim"] if u else "ad"), bm, k["aciklama"].strip(),
                      kesim.yaz(olcu), ebat, round(adet * oran, 4)))
    if not sonuc:
        raise Hata("En az bir ürün satırı ekleyin.")
    return sonuc


def is_kaydet(db, f, is_id=None, teklif_id=None):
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
            if teklif_id:
                t = db.execute("SELECT t.no, t.durum, i.durum AS is_durum, t.is_id FROM teklif t LEFT JOIN is_emri i "
                               "ON i.id = t.is_id WHERE t.id = ?", (teklif_id,)).fetchone()
                if not t or t["durum"] == "red" or (t["is_id"] and t["is_durum"] != "iptal"):
                    raise Hata("Bu teklif için zaten iş emri açılmış ya da teklif olumsuz.")
                db.execute("UPDATE teklif SET is_id = ?, durum = 'onay' WHERE id = ?", (is_id, teklif_id))
                _gecmis(db, is_id, f"{t['no']} numaralı tekliften oluşturuldu")
        db.executemany("INSERT INTO is_kalem (is_id, urun_id, kod, ad, adet, birim, birim_miktar, aciklama, "
                       "kesim, olcu, stok_adet) VALUES (?,?,?,?,?,?,?,?,?,?,?)", [(is_id, *k) for k in kalemler])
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
    for k in db.execute("SELECT urun_id, ROUND(SUM(COALESCE(stok_adet, adet)), 4) AS adet FROM is_kalem WHERE is_id = ? AND urun_id "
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
def musteri_kayitlari(db, tablo, ad):
    """Bu müşterinin iş emirleri veya teklifleri; yazım farkına (büyük/küçük, Türkçe harf) bakmaz."""
    anahtar = sade(ad)
    return [r for r in db.execute(f"SELECT * FROM {tablo} WHERE instr(arama, ?) ORDER BY id DESC", (anahtar,))
            if sade(r["musteri"]) == anahtar]


def musteri_kaydet(db, f, mid=None):
    ad, adres, yetkili, telefon = (" ".join((f.get(a) or "").split()) for a in ("ad", "adres", "yetkili", "telefon"))
    anahtar = sade(ad)
    if not anahtar:
        raise Hata("Müşteri adı gerekli.")
    with islem(db):
        if db.execute("SELECT 1 FROM musteri WHERE anahtar = ? AND id <> ?", (anahtar, mid or 0)).fetchone():
            raise Hata("Bu adla bir müşteri kartı zaten var.")
        alan = (ad, adres, yetkili, telefon, sade(f"{ad} {yetkili} {telefon}"), anahtar)
        if not mid:
            return db.execute("INSERT INTO musteri (ad, adres, yetkili, telefon, arama, anahtar) "
                              "VALUES (?,?,?,?,?,?)", alan).lastrowid
        eski = db.execute("SELECT ad FROM musteri WHERE id = ?", (mid,)).fetchone()
        if not eski:
            raise Hata("Müşteri bulunamadı.")
        if eski["ad"] != ad:  # eski teklif ve işler yeni adla kartta kalsın
            for tablo in ("is_emri", "teklif"):
                for r in musteri_kayitlari(db, tablo, eski["ad"]):
                    db.execute(f"UPDATE {tablo} SET musteri = ?, arama = replace(arama, ?, ?) WHERE id = ?",
                               (ad, sade(eski["ad"]), anahtar, r["id"]))
        db.execute("UPDATE musteri SET ad=?, adres=?, yetkili=?, telefon=?, arama=?, anahtar=? WHERE id=?",
                   (*alan, mid))
    return mid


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
