"""Teklif hazırlama."""
from datetime import date, datetime, timedelta

from . import fiyat, kesim
from .db import Hata, islem, kod_duzelt, sade, sayi
from .isler import musteri_ekle

DURUM = {"acik": "Bekliyor", "onay": "Onaylandı", "red": "Olumsuz"}
KALEM = ("kod_giris", "urun_id", "kalem_ad", "adet", "birim_miktar", "birim", "birim_fiyat", "elle", "tevkifatli",
         "aciklama", "kesim", "olcu")


def oku(db, tid):
    r = db.execute("SELECT t.*, i.no AS is_no, i.durum AS is_durum FROM teklif t "
                   "LEFT JOIN is_emri i ON i.id = t.is_id WHERE t.id = ?", (tid,)).fetchone()
    if not r:
        return None
    t = dict(r)
    t["kalemler"] = [dict(k) for k in db.execute(
        "SELECT k.*, u.endeks, u.grup FROM teklif_kalem k LEFT JOIN urun u ON u.id = k.urun_id "
        "WHERE teklif_id = ? ORDER BY k.id", (tid,))]
    for k in t["kalemler"]:
        k["miktar"] = float(fiyat.d(k["adet"]) * fiyat.d(k["birim_miktar"]))
        k["toplam"] = fiyat.kurus(fiyat.satir_toplam(k))
    t["hesap"] = fiyat.toplam(t["kalemler"], t["iskonto"], t["tevkifat"])
    t["gecti"] = t["durum"] == "acik" and t["opsiyon"] < date.today().isoformat()
    t["is_acilabilir"] = t["durum"] != "red" and (not t["is_id"] or t["is_durum"] == "iptal")
    return t


def _tarih(m, ad):
    try:
        return datetime.strptime(m or "", "%Y-%m-%d").date().isoformat()
    except ValueError:
        raise Hata(f"{ad} geçerli değil.") from None


def kalem_formu(f):
    alan = [f.getlist(a) for a in KALEM]
    if not alan[-1]:  # güncellemeden önce açılmış sayfa
        alan[-1] = [""] * len(alan[0])
    if len({len(a) for a in alan}) != 1:
        raise Hata("Teklif satırları okunamadı, sayfayı yenileyin.")
    return [dict(zip(KALEM, s)) for s in zip(*alan)]


def _kalemler(db, f):
    sonuc = []
    for k in kalem_formu(f):
        ad = " ".join(k["kalem_ad"].split())
        if not k["urun_id"] and k["kod_giris"].strip():  # listeden seçilmeden yazılıp bırakılan kod
            u = db.execute("SELECT id FROM urun WHERE aktif = 1 AND kod = ?", (kod_duzelt(k["kod_giris"]),)).fetchone()
            if not u:
                raise Hata(f"{k['kod_giris'].strip()} kodlu ürün bulunamadı.")
            k["urun_id"] = u["id"]
        if not ad and not k["urun_id"]:
            continue
        u = db.execute("SELECT * FROM urun WHERE id = ?", (k["urun_id"],)).fetchone() if k["urun_id"] else None
        if k["urun_id"] and not u:
            raise Hata(f"{ad} stokta bulunamadı.")
        adet = sayi(k["adet"], f"{ad} için adet")
        bm = sayi(k["birim_miktar"], f"{ad} için birim/adet", u["birim_miktar"] if u else 1)
        bf = sayi(k["birim_fiyat"], f"{ad} için birim fiyat")
        if adet <= 0 or bm <= 0 or bf < 0:
            raise Hata(f"{ad}: adet ve birim/adet sıfırdan büyük, fiyat sıfır veya büyük olmalı.")
        ebat, oran = kesim.olcu_coz(k["olcu"], u, ad or (u["ad"] if u else ""))
        if oran != 1 and not k["birim_miktar"].strip():
            bm = round(bm * oran, 4)
        olcu = kesim.coz(k["kesim"])
        if olcu:
            kesim.plan(olcu, kesim.olcu_mm(ebat) or kesim.boy_mm(u))  # boydan uzun parçayı yakala
        sonuc.append(dict(urun_id=u["id"] if u else None, kod=u["kod"] if u else "", ad=ad or u["ad"], adet=adet,
                          birim=(k["birim"].strip() or (u["birim"] if u else "ad"))[:12], birim_miktar=bm,
                          birim_fiyat=bf, elle=int(k["elle"] == "1"), tevkifatli=int(k["tevkifatli"] != "0"),
                          aciklama=k["aciklama"].strip()[:200], kesim=kesim.yaz(olcu), olcu=ebat))
    if not sonuc:
        raise Hata("En az bir ürün satırı ekleyin.")
    return sonuc


def kaydet(db, f, tid=None):
    al = lambda a: " ".join((f.get(a) or "").split())
    musteri = al("musteri")
    if not musteri:
        raise Hata("Müşteri adı gerekli.")
    opsiyon = _tarih(f.get("opsiyon"), "Teklif opsiyonu")
    odeme, tevkifat = f.get("odeme", type=int), f.get("tevkifat", type=int)
    if odeme not in range(5) or tevkifat not in (0, 50):
        raise Hata("Ödeme şekli veya tevkifat geçerli değil.")
    iskonto = sayi(f.get("iskonto"), "İskonto", 0)
    kalemler = _kalemler(db, f)
    h = fiyat.toplam(kalemler, iskonto, tevkifat)
    if iskonto < 0 or h["net"] < 0:
        raise Hata("İskonto, teklif toplamından büyük olamaz.")
    adres, yetkili, telefon, hazirlayan = al("adres"), al("yetkili"), al("telefon"), al("hazirlayan")
    with islem(db):
        if tid:
            t = db.execute("SELECT no, durum FROM teklif WHERE id = ?", (tid,)).fetchone()
            if not t or t["durum"] != "acik":
                raise Hata("Yalnızca bekleyen teklifler düzenlenebilir.")
            no = t["no"]
        else:
            onek = f"TK-{date.today().year}-"
            son = db.execute("SELECT MAX(CAST(SUBSTR(no, ?) AS INTEGER)) FROM teklif WHERE no LIKE ?",
                             (len(onek) + 1, onek + "%")).fetchone()[0] or 0
            no = f"{onek}{son + 1:04d}"
        alan = dict(musteri=musteri, adres=adres, yetkili=yetkili, telefon=telefon, hazirlayan=hazirlayan,
                    opsiyon=opsiyon, odeme=odeme, tevkifat=tevkifat, iskonto=iskonto,
                    notlar=(f.get("notlar") or "").strip(), genel=float(h["genel"]),
                    kur=sayi(f.get("kur"), "Kur", float(fiyat.Fiyatlar(db).kur)),
                    arama=sade(" ".join([no, musteri, yetkili, *(f"{k['kod']} {k['ad']}" for k in kalemler)])))
        if tid:
            db.execute(f"UPDATE teklif SET {', '.join(a + '=:' + a for a in alan)} WHERE id=:id", {**alan, "id": tid})
            db.execute("DELETE FROM teklif_kalem WHERE teklif_id = ?", (tid,))
        else:
            alan.update(no=no, tarih=date.today().isoformat())
            tid = db.execute(f"INSERT INTO teklif ({', '.join(alan)}) VALUES ({', '.join(':' + a for a in alan)})",
                             alan).lastrowid
        for k in kalemler:
            k["teklif_id"] = tid
            db.execute(f"INSERT INTO teklif_kalem ({', '.join(k)}) VALUES ({', '.join(':' + a for a in k)})", k)
        musteri_ekle(db, musteri, adres, yetkili, telefon)
    return tid


def yeni_opsiyon():
    return (date.today() + timedelta(days=3)).isoformat()


def durum_degistir(db, tid, durum):
    if durum not in DURUM:
        raise Hata("Geçersiz durum.")
    with islem(db):
        t = db.execute("SELECT t.is_id, i.durum FROM teklif t LEFT JOIN is_emri i ON i.id = t.is_id "
                       "WHERE t.id = ?", (tid,)).fetchone()
        if not t:
            raise Hata("Teklif bulunamadı.")
        if t["is_id"] and t["durum"] != "iptal" and durum != "onay":
            raise Hata("Bu teklifin iş emri var. Önce iş emrini iptal edin.")
        db.execute("UPDATE teklif SET durum = ? WHERE id = ?", (durum, tid))
