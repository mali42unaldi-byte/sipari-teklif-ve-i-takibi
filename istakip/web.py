"""Flask uygulaması."""
import hashlib
import hmac
import ipaddress
import re
import secrets
import sqlite3
import threading
import time
from contextlib import closing
from datetime import date, datetime, timedelta

from flask import (Flask, abort, flash, g, jsonify, redirect, render_template, request, send_file,
                   session, url_for)
from werkzeug.datastructures import MultiDict
from werkzeug.security import check_password_hash, generate_password_hash

from . import __version__, ayar, excel, fiyat, guncelleme, isler, kesim, takim, teklif
from .db import Hata, baglan, bicim, hazirla, islem, kod_duzelt, sade, sayi, yedekle
from .grup import GRUP, OZGUL

app = Flask(__name__)
ACILIS = secrets.token_hex(4)
_sayac = 0
_kilit = threading.Lock()
_denemeler = {}


def olustur():
    hazirla()
    c = ayar.yaz()  # ilk açılışta gizli anahtarı üretir
    app.config.update(SECRET_KEY=c["secret"], MAX_CONTENT_LENGTH=32 * 1024 * 1024,
                      MAX_FORM_PARTS=5000, SESSION_COOKIE_NAME="istakip",
                      SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_HTTPONLY=True,
                      PERMANENT_SESSION_LIFETIME=timedelta(days=30))
    return app


def db():
    if "db" not in g:
        g.db = baglan()
    return g.db


@app.teardown_appcontext
def _kapat(_):
    d = g.pop("db", None)
    if d:
        d.close()


# ---------- güvenlik ----------
def _guvenli_host(host):
    """Kötü niyetli bir alan adının yerel programa yönlendirilmesini (DNS rebinding) engeller."""
    ad = re.sub(r":\d+$", "", host).strip("[]").lower()
    if "." not in ad and ":" not in ad:
        return True  # localhost veya bilgisayar adı
    if ad.endswith(".local"):
        return True
    try:
        ipaddress.ip_address(ad)
        return True
    except ValueError:
        return False


def _parola_izi(c):
    return hashlib.sha256((c["secret"] + c["sifre"]).encode()).hexdigest()[:24]


@app.before_request
def _on_kontrol():
    if not _guvenli_host(request.host):
        abort(400)
    if request.endpoint in ("static", "saglik", "manifest"):
        return None
    if request.method == "POST":
        gelen = request.form.get("_csrf") or request.headers.get("X-CSRF") or ""
        beklenen = session.get("csrf")
        if not beklenen or not hmac.compare_digest(gelen.encode(), beklenen.encode()):
            flash("Oturum süresi dolmuş, işlemi tekrar yapın.", "hata")
            return redirect(request.path if request.endpoint == "giris" else url_for("panel"))
    if request.endpoint != "giris":
        c = ayar.oku()
        if c["sifre"] and session.get("giris") != _parola_izi(c):
            if request.path.startswith("/api/"):
                return jsonify(hata="giris"), 401
            return redirect(url_for("giris"))
    return None


@app.after_request
def _son(yanit):
    global _sayac
    if request.method == "POST":
        with _kilit:
            _sayac += 1
    yanit.headers["X-Content-Type-Options"] = "nosniff"
    yanit.headers["X-Frame-Options"] = "DENY"
    yanit.headers["Referrer-Policy"] = "same-origin"
    if request.endpoint != "static":
        yanit.headers["Cache-Control"] = "no-store"
    return yanit


@app.errorhandler(Hata)
def _hata(e):
    if "db" in g and g.db.in_transaction:
        g.db.execute("ROLLBACK")
    flash(str(e), "hata")
    return redirect(_geri())


@app.errorhandler(404)
@app.errorhandler(400)
@app.errorhandler(413)
@app.errorhandler(500)
def _http_hata(e):
    metin = {404: "Aradığınız kayıt bulunamadı.", 413: "Dosya çok büyük (en fazla 32 MB)."}.get(
        e.code, "Beklenmeyen bir sorun oluştu. Tekrar deneyin.")
    return render_template("hata.html", metin=metin), e.code


def _geri():
    """Formdaki 'geri' yolu yalnızca bu sitenin içine olabilir."""
    y = request.form.get("geri", "")
    return y if re.match(r"/(?![/\\])", y) and "\n" not in y and "\r" not in y else url_for("panel")


# ---------- şablon yardımcıları ----------
@app.context_processor
def _ortak():
    session.permanent = True
    session.setdefault("csrf", secrets.token_hex(16))
    c = ayar.oku()
    return dict(csrf=session["csrf"], surum=__version__, firma=_ayar("firma", "İş Takip"),
                sayilar=_sayilar(), rev=f"{ACILIS}-{_sayac}", sifre_var=bool(c["sifre"]),
                bugun=date.today().isoformat())


app.jinja_env.filters["sayi"] = bicim


@app.template_filter("para")
def _para(x):
    """12345.6 -> 12.345,60"""
    return f"{fiyat.kurus(x):,.2f}".translate(str.maketrans(",.", ".,"))


@app.template_filter("tarih")
def _tarih(m, yil=False):
    if not m:
        return ""
    aylar = "Oca Şub Mar Nis May Haz Tem Ağu Eyl Eki Kas Ara".split()
    d = datetime.strptime(m[:10], "%Y-%m-%d")
    return f"{d.day} {aylar[d.month - 1]}" + (f" {d.year}" if yil or d.year != date.today().year else "") + \
        (f" {m[11:16]}" if len(m) > 10 else "")


@app.template_filter("olcu")
def _olcu(m):
    """Satıra yazılan boy ya da sac ölçüsünün okunur hali."""
    return "" if not m else f"Ölçü {m} mm" if "x" in m else f"Boy {m} m"


def _ayar(anahtar, varsayilan=""):
    r = db().execute("SELECT deger FROM ayar WHERE anahtar = ?", (anahtar,)).fetchone()
    return r[0] if r else varsayilan


def _sayilar():
    r = db().execute(
        "SELECT COALESCE(SUM(durum='bekliyor'),0) bekliyor, COALESCE(SUM(durum='uretimde'),0) uretimde, "
        "COALESCE(SUM(durum='hazir'),0) hazir, COALESCE(SUM(durum IN ('bekliyor','uretimde') AND termin<>'' "
        "AND termin < ?),0) geciken FROM is_emri", (date.today().isoformat(),)).fetchone()
    azalan = db().execute("SELECT COUNT(*) FROM stok WHERE azalan").fetchone()[0]
    eksik = db().execute("SELECT COUNT(*) FROM stok WHERE kullanilabilir < 0").fetchone()[0]
    return {**dict(r), "acik": r["bekliyor"] + r["uretimde"], "azalan": azalan, "eksik": eksik}


# ---------- giriş ----------
@app.route("/giris", methods=["GET", "POST"])
def giris():
    c = ayar.oku()
    if not c["sifre"]:
        return redirect(url_for("panel"))
    if request.method == "POST":
        ip, an = request.remote_addr, time.monotonic()
        with _kilit:
            son = [t for t in _denemeler.get(ip, []) if an - t < 60]
            _denemeler[ip] = son + ([an] if len(son) < 5 else [])
        if len(son) >= 5:
            flash("Çok fazla deneme yapıldı. Bir dakika bekleyin.", "hata")
        elif check_password_hash(c["sifre"], request.form.get("sifre", "")):
            _denemeler.pop(ip, None)
            session["giris"] = _parola_izi(c)
            return redirect(url_for("panel"))
        else:
            flash("Şifre hatalı.", "hata")
        return redirect(url_for("giris"))
    return render_template("giris.html")


@app.post("/cikis")
def cikis():
    session.clear()
    return redirect(url_for("giris"))


# ---------- panel ve ekran ----------
@app.get("/")
def panel():
    return render_template(
        "panel.html",
        aktif=isler.listele(db(), "durum IN ('bekliyor','uretimde')", sinir=8),
        hazir=isler.listele(db(), "durum = 'hazir'", sinir=8),
        azalan=db().execute("SELECT * FROM stok WHERE azalan ORDER BY kullanilabilir - kritik, kod LIMIT 8")
        .fetchall(),
        excel_oto=_ayar("excel_oto").partition("|"),
        urun_var=db().execute("SELECT 1 FROM fiyat_kod LIMIT 1").fetchone(), f=fiyat.Fiyatlar(db()),
        stok_girilmis=db().execute("SELECT 1 FROM urun WHERE aktif = 1 AND (mevcut <> 0 OR kritik > 0) LIMIT 1").fetchone())


@app.get("/ekran")
def ekran():
    return render_template("ekran.html",
                           isler=isler.listele(db(), "durum IN ('bekliyor','uretimde')"),
                           hazir=isler.listele(db(), "durum = 'hazir'"))


@app.get("/api/durum")
def api_durum():
    hazir = db().execute("SELECT id, no || ' · ' || musteri FROM is_emri WHERE durum='hazir' "
                         "ORDER BY hazir_tarih DESC LIMIT 200").fetchall()
    azalan = db().execute("SELECT id, kod || ' · ' || ad FROM stok WHERE azalan LIMIT 1000").fetchall()
    g_durum = guncelleme.durum()
    return jsonify(rev=f"{ACILIS}-{_sayac}", surum=__version__, sayilar=_sayilar(),
                   hazir=[list(h) for h in hazir], azalan=[list(a) for a in azalan],
                   yeni_surum=g_durum.get("yeni"))


# ---------- iş emirleri ----------
SEKME = {"acik": ("Açık", "durum IN ('bekliyor','uretimde','hazir')"), "hazir": ("Hazır", "durum='hazir'"),
         "eksik": ("Stok bekleyen", "durum IN ('bekliyor','uretimde')"),
         "geciken": ("Geciken", "durum IN ('bekliyor','uretimde') AND termin<>'' AND termin < :b"),
         "teslim": ("Teslim", "durum='teslim'"), "iptal": ("İptal", "durum='iptal'")}


@app.get("/isler")
def is_listesi():
    sekme = request.args.get("s") if request.args.get("s") in SEKME else "acik"
    gorunum = "pano" if request.args.get("g") == "pano" else "liste"
    q = request.args.get("q", "").strip()
    kosul, p = SEKME[sekme][1].replace(":b", "?"), ([date.today().isoformat()] if sekme == "geciken" else [])
    if gorunum == "pano":
        kosul, p, sekme = SEKME["acik"][1], [], "acik"
    for kelime in sade(q).split():
        kosul += " AND instr(arama, ?)"
        p.append(kelime)
    if sekme == "eksik":
        # sayılar bizden geliyor, soru işareti sınırına takılmasın
        kosul += f" AND id IN (SELECT is_id FROM is_kalem WHERE id IN ({','.join(map(str, isler.eksikler(db())))}))"
    if sekme in ("teslim", "iptal"):
        kosul = f"id IN (SELECT id FROM is_emri WHERE {kosul} ORDER BY id DESC LIMIT 200)"
    liste = isler.listele(db(), kosul, p)
    sutunlar = []
    if gorunum == "pano":
        adlar = [a[0] for a in db().execute("SELECT ad FROM asama ORDER BY sira")]
        adlar += [i["durum_ad"] for i in liste if i["durum"] == "uretimde"]
        for durum, ad in [("bekliyor", "Bekliyor"), *(("uretimde", a) for a in dict.fromkeys(adlar)),
                          ("hazir", "Hazır")]:
            sutunlar.append((ad, durum, [i for i in liste if i["durum"] == durum and i["durum_ad"] == ad]))
    return render_template("isler.html", isler=liste, sekme=sekme, sekmeler=SEKME, q=q, gorunum=gorunum,
                           sutunlar=sutunlar)


def _form_verisi():
    return dict(asamalar=[a[0] for a in db().execute("SELECT ad FROM asama ORDER BY sira")],
                personel=[p[0] for p in db().execute("SELECT ad FROM personel ORDER BY ad")],
                takimlar=takim.liste(db()))


def _formdan(f):
    """Hatalı gönderimde yazılanlar kaybolmasın diye formu geri doldurur."""
    k = [{**k, "ad": k["kalem_ad"]} for k in isler.kalem_formu(f)]
    return dict(musteri=f.get("musteri"), yetkili=f.get("yetkili"), telefon=f.get("telefon"),
                sorumlu=f.get("sorumlu"), termin=f.get("termin"), acil=f.get("acil"), notlar=f.get("notlar"),
                kalemler=k,
                asamalar=[dict(ad=a) for a in f.getlist("asama")])


@app.route("/isler/yeni", methods=["GET", "POST"])
def is_yeni():
    i, t = None, None
    tid = request.values.get("teklif", type=int)
    if tid:
        t = teklif.oku(db(), tid) or abort(404)
        if not t["is_acilabilir"]:
            flash("Bu teklif için iş emri açılamaz.", "hata")
            return redirect(url_for("teklif_detay", tid=tid))
        i = dict(musteri=t["musteri"], yetkili=t["yetkili"], telefon=t["telefon"], sorumlu="", termin="",
                 notlar=t["notlar"], asamalar=[], kalemler=[_yazilir(k) for k in t["kalemler"]])
    if request.method == "POST":
        try:
            yeni = isler.is_kaydet(db(), request.form, teklif_id=tid)
            flash("İş emri oluşturuldu.", "tamam")
            if isler.is_oku(db(), yeni)["eksik"]:
                flash("Stokta yetmeyen ürünler var, Eksikler sayfasına eklendi.", "stok")
            return redirect(url_for("is_detay", is_id=yeni))
        except Hata as e:
            flash(str(e), "hata")
            i = _formdan(request.form)
    return render_template("is_form.html", i=_olculu(i), konum=0, teklif=t,
                           baslik=f"{t['no']} için iş emri" if t else "Yeni iş emri", **_form_verisi())


def _olculu(i):
    for k in i["kalemler"] if i else []:
        k["olcu_bilgi"] = kesim.olcu_bilgi(
            db().execute("SELECT * FROM urun WHERE id = ?", (k["urun_id"] or 0,)).fetchone())
    return i


def _yazilir(k):
    """Sayıları form alanına yazılacak biçime çevirir."""
    return {**k, **{a: bicim(k[a]) for a in ("adet", "birim_miktar", "birim_fiyat") if a in k}}


@app.route("/isler/<int:is_id>/duzenle", methods=["GET", "POST"])
def is_duzenle(is_id):
    i = isler.is_oku(db(), is_id) or abort(404)
    baslik, konum = f"{i['no']} düzenle", i["konum"]
    if request.method == "POST":
        try:
            isler.is_kaydet(db(), request.form, is_id)
            flash("Değişiklikler kaydedildi.", "tamam")
            return redirect(url_for("is_detay", is_id=is_id))
        except Hata as e:
            flash(str(e), "hata")
            i = _formdan(request.form)
    elif not i["acik"]:
        flash("Yalnızca bekleyen veya üretimdeki iş emirleri düzenlenebilir.", "hata")
        return redirect(url_for("is_detay", is_id=is_id))
    else:
        i["kalemler"] = [_yazilir(k) for k in i["kalemler"]]
    return render_template("is_form.html", i=_olculu(i), konum=konum, baslik=baslik, is_id=is_id, **_form_verisi())


@app.get("/isler/<int:is_id>")
def is_detay(is_id):
    i = isler.is_oku(db(), is_id) or abort(404)
    gecmis = db().execute("SELECT * FROM is_gecmis WHERE is_id = ? ORDER BY id DESC LIMIT 100", (is_id,))
    return render_template("is_detay.html", i=i, gecmis=gecmis.fetchall())


@app.get("/isler/<int:is_id>/yazdir")
def is_yazdir(is_id):
    return render_template("is_yazdir.html", i=isler.is_oku(db(), is_id) or abort(404))


@app.post("/isler/<int:is_id>/asama")
def is_asama(is_id):
    try:
        hedef, beklenen = int(request.form["hedef"]), int(request.form["konum"])
    except (KeyError, ValueError):
        raise Hata("Geçersiz aşama.") from None
    isler.asama_git(db(), is_id, hedef, beklenen)
    i = isler.is_oku(db(), is_id)
    flash(f"{i['no']}: {i['durum_ad']}", "tamam")
    return redirect(_geri())


@app.post("/isler/<int:is_id>/iptal")
def is_iptal(is_id):
    isler.iptal(db(), is_id)
    flash("İş emri iptal edildi, ayrılan stok serbest bırakıldı.", "tamam")
    return redirect(url_for("is_detay", is_id=is_id))


@app.post("/isler/<int:is_id>/ac")
def is_ac(is_id):
    isler.yeniden_ac(db(), is_id)
    flash("İş emri yeniden açıldı.", "tamam")
    return redirect(url_for("is_detay", is_id=is_id))


# ---------- stok ----------
SAYFA = 60


@app.get("/stok/sayim", endpoint="stok_sayim")
@app.get("/stok")
def stok_listesi():
    giris = request.path == "/stok/sayim"
    odeme = request.args.get("o", 0, type=int)
    odeme = odeme if odeme in range(5) else 0
    q, azalan = request.args.get("q", "").strip(), request.args.get("s") == "azalan"
    sec = request.args.get("g") if request.args.get("g") in GRUP else None
    sayfa = max(1, min(request.args.get("p", 1, type=int), 10 ** 6))
    kosul, p = ["1"], []
    if azalan:
        kosul.append("azalan")
    for kelime in sade(q).split():
        kosul.append("instr(arama, ?)")
        p.append(kelime)
    sayilar = dict(db().execute(f"SELECT grup, COUNT(*) FROM stok WHERE {' AND '.join(kosul)} GROUP BY grup", p).fetchall())
    if sec:
        kosul.append("grup = ?")
        p.append(sec)
    toplam = sayilar.get(sec, 0) if sec else sum(sayilar.values())
    f = fiyat.Fiyatlar(db())
    urunler = [{**dict(u), "fiyatlar": f.hepsi(u["endeks"], u["grup"]), "olcu": kesim.olcu_bilgi(u)} for u in db().execute(
        f"SELECT * FROM stok WHERE {' AND '.join(kosul)} ORDER BY azalan DESC, kod LIMIT ? OFFSET ?",
        (*p, SAYFA, (sayfa - 1) * SAYFA))]

    def yol(**ek):
        a = {**dict(g=sec, q=q or None, s="azalan" if azalan else None, o=odeme or None, p=None), **ek}
        return url_for("stok_sayim" if giris else "stok_listesi", **a)
    return render_template("stok_sayim.html" if giris else "stok.html", urunler=urunler, odeme=odeme, odemeler=fiyat.ODEME,
                           q=q, azalan=azalan, sec=sec, grup_sayi=sayilar, gruplar=GRUP, yol=yol, sayfa=sayfa, toplam=toplam,
                           sayfa_sayisi=max(1, -(-toplam // SAYFA)))


@app.route("/stok/yeni", methods=["GET", "POST"])
@app.route("/stok/<int:urun_id>/duzenle", methods=["GET", "POST"])
def urun_form(urun_id=None):
    sec = request.args.get("g")
    u = dict(grup=sec, birim="m" if sec in ("profil", "sdm") else "kg") if sec in GRUP else None
    if urun_id:
        u = db().execute("SELECT * FROM stok WHERE id = ?", (urun_id,)).fetchone() or abort(404)
        u = {**dict(u), "boy": u["boy"] or "", **{a: bicim(u[a]) for a in ("birim_miktar", "kritik", "en", "kalinlik")}}
    if request.method == "POST":
        try:
            yeni = isler.urun_kaydet(db(), request.form, urun_id)
            flash("Ürün kaydedildi.", "tamam")
            return redirect(url_for("urun_detay", urun_id=yeni))
        except Hata as e:
            flash(str(e), "hata")
            u = request.form
    return render_template("urun_form.html", u=u, urun_id=urun_id, f=fiyat.Fiyatlar(db()), gruplar=GRUP,
                           ozgul=float(_ayar("ozgul", OZGUL)))


@app.get("/stok/<int:urun_id>")
def urun_detay(urun_id):
    u = db().execute("SELECT * FROM stok WHERE id = ?", (urun_id,)).fetchone() or abort(404)
    hareketler = db().execute("SELECT * FROM stok_hareket WHERE urun_id = ? ORDER BY id DESC LIMIT 100",
                              (urun_id,)).fetchall()
    acik = db().execute(
        "SELECT i.id, i.no, i.musteri, SUM(COALESCE(k.stok_adet, k.adet)) adet FROM is_kalem k JOIN is_emri i ON i.id = k.is_id "
        "WHERE k.urun_id = ? AND i.durum IN ('bekliyor','uretimde') GROUP BY i.id", (urun_id,)).fetchall()
    return render_template("urun_detay.html", u=u, hareketler=hareketler, acik=acik, odeme=fiyat.ODEME,
                           fiyatlar=fiyat.Fiyatlar(db()).hepsi(u["endeks"], u["grup"]), grup=GRUP.get(u["grup"]))


@app.post("/stok/<int:urun_id>/hareket")
def urun_hareket(urun_id):
    isler.stok_isle(db(), urun_id, request.form.get("tur"), request.form.get("miktar"),
                    (request.form.get("aciklama") or "").strip()[:200])
    flash("Stok güncellendi.", "tamam")
    return redirect(_geri())


@app.post("/stok/<int:urun_id>/sil")
def urun_sil(urun_id):
    isler.urun_sil(db(), urun_id)
    flash("Ürün silindi.", "tamam")
    return redirect(url_for("stok_listesi"))


@app.post("/stok/sayim")
def stok_sayim_kaydet():
    n = isler.toplu_sayim(db(), request.form)
    flash(f"{n} ürün güncellendi." if n else "Değişen satır yok.", "tamam")
    return redirect(_geri())


@app.get("/stok/excel")
def stok_excel():
    sec = request.args.get("g") if request.args.get("g") in GRUP else None
    return send_file(excel.disa_aktar(db(), sec), as_attachment=True,
                     download_name=f"stok-{sec + '-' if sec else ''}{date.today().isoformat()}.xlsx")


def _ara(tablo, alanlar, sinir=12):
    kelimeler = sade(request.args.get("q", "")).split()[:6]
    if not kelimeler:  # boş kutuya tıklanınca Excel'deki gibi liste açılsın
        return [dict(r) for r in db().execute(f"SELECT {alanlar} FROM {tablo} ORDER BY arama LIMIT 50")]
    kosul = " AND ".join(["instr(arama, ?)"] * len(kelimeler))
    return [dict(r) for r in db().execute(
        f"SELECT {alanlar} FROM {tablo} WHERE {kosul} ORDER BY instr(arama, ?), arama LIMIT {sinir}",
        (*kelimeler, kelimeler[0]))]


@app.get("/api/urunler")
def api_urunler():
    aranan = kod_duzelt(request.args.get("q", ""))
    return jsonify([{**r, "tam": r["kod"] == aranan} for r in _fiyatli(_ara(
        "stok", "id, kod, ad, kullanilabilir, birim, birim_miktar, boy, en, grup, endeks"))])


def _fiyatli(urunler):
    f = fiyat.Fiyatlar(db())
    return [{**r, "fiyatlar": f.hepsi(r.pop("endeks"), r["grup"]), "boy_mm": kesim.boy_mm(r),
             "olcu": kesim.olcu_bilgi(r)} for r in urunler]


@app.get("/api/musteriler")
def api_musteriler():
    return jsonify(_ara("musteri", "ad, yetkili, telefon, adres"))


# ---------- takımlar ----------
@app.get("/takimlar")
def takim_listesi():
    f = fiyat.Fiyatlar(db())
    pesin = {}
    for t in takim.liste(db()):
        kl = takim.kalemler(db(), t["id"])
        tutar = [f.birim(k["endeks"], 0, k["grup"]) for k in kl]
        if kl and None not in tutar:
            pesin[t["id"]] = sum(b * fiyat.d(k["adet"]) * fiyat.d(k["birim_miktar"]) for b, k in zip(tutar, kl))
    return render_template("takimlar.html", takimlar=takim.liste(db()), pesin=pesin)


@app.route("/takimlar/yeni", methods=["GET", "POST"])
@app.route("/takimlar/<int:tid>", methods=["GET", "POST"])
def takim_form(tid=None):
    t = (db().execute("SELECT * FROM takim WHERE id = ?", (tid,)).fetchone() or abort(404)) if tid else None
    ad, kl = t["ad"] if t else "", [_yazilir({**k, "urun_id": k["id"]}) for k in takim.kalemler(db(), tid or 0)]
    if request.method == "POST":
        try:
            takim.kaydet(db(), request.form, tid)
            flash("Takım kaydedildi.", "tamam")
            return redirect(url_for("takim_listesi"))
        except Hata as e:
            flash(str(e), "hata")
            al = request.form.getlist
            ad = request.form.get("ad", "")
            kl = [dict(urun_id=u, kod=k, ad=a, adet=n)
                  for u, k, a, n in zip(al("urun_id"), al("kod_giris"), al("kalem_ad"), al("adet"))]
    return render_template("takim_form.html", ad=ad, kalemler=kl, tid=tid, baslik=t["ad"] if t else "Yeni takım")


@app.post("/takimlar/<int:tid>/sil")
def takim_sil(tid):
    with islem(db()) as d:
        d.execute("DELETE FROM takim WHERE id = ?", (tid,))
    flash("Takım silindi.", "tamam")
    return redirect(url_for("takim_listesi"))


@app.get("/api/takim/<int:tid>")
def api_takim(tid):
    return jsonify(_fiyatli(takim.kalemler(db(), tid)))


# ---------- müşteriler ----------
@app.get("/musteriler")
def musteri_listesi():
    q = request.args.get("q", "").strip()
    sayfa = max(1, min(request.args.get("p", 1, type=int), 10 ** 6))
    p = sade(q).split()
    k = " AND ".join(["instr(arama || ' ' || telefon, ?)"] * len(p)) or "1"
    toplam = db().execute(f"SELECT COUNT(*) FROM musteri WHERE {k}", p).fetchone()[0]
    return render_template(
        "musteriler.html", q=q, sayfa=sayfa, toplam=toplam, sayfa_sayisi=max(1, -(-toplam // SAYFA)),
        musteriler=db().execute(f"SELECT * FROM musteri WHERE {k} ORDER BY arama LIMIT ? OFFSET ?",
                                (*p, SAYFA, (sayfa - 1) * SAYFA)).fetchall())


@app.route("/musteriler/yeni", methods=["GET", "POST"])
@app.route("/musteriler/<int:mid>", methods=["GET", "POST"])
def musteri_kart(mid=None):
    m = (db().execute("SELECT * FROM musteri WHERE id = ?", (mid,)).fetchone() or abort(404)) if mid else None
    kart = m
    if request.method == "POST":
        try:
            yeni = isler.musteri_kaydet(db(), request.form, mid)
            flash("Müşteri kartı kaydedildi.", "tamam")
            return redirect(url_for("musteri_kart", mid=yeni))
        except Hata as e:
            flash(str(e), "hata")
            kart = request.form
    al = lambda tablo: isler.musteri_kayitlari(db(), tablo, m["ad"])[:50] if m else []
    return render_template("musteri_kart.html", m=kart, mid=mid, baslik=m["ad"] if m else "Yeni müşteri",
                           teklifler=al("teklif"), isler=al("is_emri"), durumlar=teklif.DURUM)


@app.post("/musteriler/<int:mid>/sil")
def musteri_sil(mid):
    with islem(db()) as d:
        d.execute("DELETE FROM musteri WHERE id = ?", (mid,))
    flash("Müşteri kartı silindi. Teklifleri ve iş emirleri duruyor.", "tamam")
    return redirect(url_for("musteri_listesi"))


# ---------- ayarlar ----------
@app.get("/ayarlar")
def ayarlar():
    c = ayar.oku()
    ip = ayar.yerel_ip() if c["ag_erisimi"] else None
    return render_template(
        "ayarlar.html", c=c, adres=f"http://{ip}:{c['port']}" if ip else None, g=guncelleme.durum(),
        kurulu=ayar.KURULU, firma_ad=_ayar("firma"),
        asama_metin="\n".join(a[0] for a in db().execute("SELECT ad FROM asama ORDER BY sira")),
        personel_metin="\n".join(a[0] for a in db().execute("SELECT ad FROM personel ORDER BY ad")),
        metin={a: _ayar(a) for a in ("unvan", "iletisim", "banka", "teklif_not")}, logo=LOGO.exists(),
        excel_oto=_ayar("excel_oto").partition("|"), fiyat_var=db().execute("SELECT 1 FROM fiyat_kod LIMIT 1").fetchone(),
        musteri_sayisi=db().execute("SELECT COUNT(*) FROM musteri").fetchone()[0])


def _satirlar(ad):
    return list(dict.fromkeys(" ".join(s.split())[:60] for s in request.form.get(ad, "").splitlines()
                              if s.strip()))


@app.post("/ayarlar/genel")
def ayar_genel():
    asamalar, personel = _satirlar("asamalar"), _satirlar("personel")
    if len(asamalar) > 12:
        raise Hata("En fazla 12 aşama tanımlanabilir.")
    if {sade(a) for a in asamalar} & {"bekliyor", "hazir", "teslim edildi", "iptal"}:
        raise Hata("Bekliyor, Hazır ve Teslim edildi zaten vardır; yalnızca aradaki aşamaları yazın.")
    with islem(db()) as d:
        d.execute("INSERT OR REPLACE INTO ayar VALUES ('firma', ?)",
                  (request.form.get("firma", "").strip()[:60] or "İş Takip",))
        for a in ("unvan", "iletisim", "banka", "teklif_not"):
            fiyat.ayar_yaz(d, a, "\n".join(x.strip() for x in request.form.get(a, "").strip().splitlines()))
        d.execute("DELETE FROM asama")
        d.executemany("INSERT INTO asama (ad, sira) VALUES (?,?)", [(a, i) for i, a in enumerate(asamalar, 1)])
        d.execute("DELETE FROM personel")
        d.executemany("INSERT INTO personel (ad) VALUES (?)", [(p,) for p in personel])
    flash("Ayarlar kaydedildi.", "tamam")
    return redirect(url_for("ayarlar"))


@app.post("/ayarlar/excel")
def ayar_excel():
    dosya = request.files.get("dosya")
    if not dosya or not dosya.filename:
        raise Hata("Önce bir Excel dosyası seçin.")
    o = excel.ice_aktar(db(), dosya.stream, bool(request.form.get("fiyat")))
    flash(f"Aktarıldı: {o['yeni_urun']} yeni ürün, {o['guncel_urun']} güncellenen ürün, "
          f"{o['stok']} stok sayımı, {o['yeni_musteri']} yeni müşteri, {o['personel']} personel, {o['fiyat']} fiyat, {o['takim']} takım"
          + (f". {o['atlanan']} satır eksik veya hatalı olduğu için atlandı" if o["atlanan"] else "") + ".",
          "tamam")
    if o["cakisan"]:
        flash("Aynı stok kodu farklı ürünlerde kullanılmış, yalnızca ilki alındı. Alınmayanlar: "
              + ", ".join(o["cakisan"][:10]), "hata")
    return redirect(_geri() if request.form.get("geri") else url_for("ayarlar"))


@app.post("/ayarlar/sifre")
def ayar_sifre():
    c = ayar.oku()
    yeni = request.form.get("yeni", "")
    if c["sifre"] and not check_password_hash(c["sifre"], request.form.get("eski", "")):
        flash("Mevcut şifre hatalı.", "hata")
    elif yeni and len(yeni) < 6:
        flash("Şifre en az 6 karakter olmalı.", "hata")
    elif not yeni and c["ag_erisimi"]:
        flash("Telefon ve ağ erişimi açıkken şifre kaldırılamaz.", "hata")
    else:
        c = ayar.yaz(sifre=generate_password_hash(yeni) if yeni else "")
        session["giris"] = _parola_izi(c)
        flash("Şifre değiştirildi." if yeni else "Şifre kaldırıldı.", "tamam")
    return redirect(url_for("ayarlar"))


@app.get("/ayarlar/yedek")
def ayar_yedek():
    ad = f"elle-{datetime.now():%Y%m%d-%H%M%S}.db"
    yol = yedekle(ad)
    return send_file(yol, as_attachment=True, download_name=f"istakip-{ad}")


@app.post("/ayarlar/guncelleme")
def ayar_guncelleme():
    is_ = request.form.get("is")
    if is_ == "oto":
        ayar.yaz(otomatik_guncelle=bool(request.form.get("oto")))
        flash("Kaydedildi.", "tamam")
    elif is_ == "kontrol":
        yeni = guncelleme.kontrol()
        d = guncelleme.durum()
        if d.get("hata"):
            flash(d["hata"], "hata")
        else:
            flash(f"Yeni sürüm bulundu: {yeni}" if yeni else "Program güncel.", "tamam")
    elif is_ == "kur" and ayar.KURULU:
        (ayar.VERI / "guncelle.istek").write_text("elle", encoding="utf-8")
        return render_template("guncelleniyor.html")
    return redirect(url_for("ayarlar"))


LOGO = ayar.VERI / "logo.img"


@app.post("/ayarlar/logo")
def ayar_logo():
    dosya = request.files.get("logo")
    veri = dosya.read() if dosya else b""
    if not veri:
        LOGO.unlink(missing_ok=True)
    elif veri.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff")):
        LOGO.write_bytes(veri)
    else:
        raise Hata("Logo PNG veya JPG olmalı.")
    flash("Logo kaydedildi." if veri else "Logo kaldırıldı.", "tamam")
    return redirect(url_for("ayarlar"))


@app.get("/logo")
def logo():
    if not LOGO.exists():
        abort(404)
    with open(LOGO, "rb") as f:
        png = f.read(4) == b"\x89PNG"
    return send_file(LOGO, mimetype="image/png" if png else "image/jpeg")


# ---------- teklif ----------
@app.get("/teklif")
def teklif_listesi():
    s, q = request.args.get("s"), request.args.get("q", "").strip()
    s = s if s in (*teklif.DURUM, "tumu") else "acik"
    kosul, p = ("1", []) if s == "tumu" else ("durum = ?", [s])
    for kelime in sade(q).split():
        kosul += " AND instr(arama, ?)"
        p.append(kelime)
    return render_template("teklifler.html", s=s, q=q, durumlar=teklif.DURUM, odeme=fiyat.ODEME, teklifler=db().execute(
        f"SELECT * FROM teklif WHERE {kosul} ORDER BY id DESC LIMIT 200", p).fetchall())


def _teklif_form(t, baslik, tid=None):
    f = fiyat.Fiyatlar(db())
    for k in t["kalemler"]:
        u = db().execute("SELECT * FROM urun WHERE id = ?", (k["urun_id"] or 0,)).fetchone()
        k["fiyatlar"] = f.hepsi(u["endeks"], u["grup"]) if u else []
        k["olcu_bilgi"] = kesim.olcu_bilgi(u)
        k["kod"] = u["kod"] if u else k.get("kod_giris", "")
    return render_template("teklif_form.html", t=t, baslik=baslik, tid=tid, odeme=fiyat.ODEME, kur=float(f.kur),
                           personel=_form_verisi()["personel"], takimlar=takim.liste(db()))


def _teklif_formdan(f):
    t = {a: f.get(a, "") for a in ("musteri", "adres", "yetkili", "telefon", "hazirlayan", "opsiyon", "iskonto",
                                   "notlar", "kur")}
    return {**t, "odeme": f.get("odeme", 0, int), "tevkifat": f.get("tevkifat", 0, int),
            "kalemler": [{**k, "ad": k["kalem_ad"], "elle": k["elle"] == "1", "tevkifatli": k["tevkifatli"] != "0"}
                         for k in teklif.kalem_formu(f)]}


def _teklif_kaydedildi(tid):
    if request.form.get("sonra") == "yazdir":
        return redirect(url_for("teklif_yazdir", tid=tid, oto=1))
    flash("Teklif kaydedildi.", "tamam")
    return redirect(url_for("teklif_detay", tid=tid))


@app.route("/teklif/yeni", methods=["GET", "POST"])
def teklif_yeni():
    t = dict(opsiyon=teklif.yeni_opsiyon(), odeme=0, tevkifat=0, kalemler=[], hazirlayan=session.get("hazirlayan", ""))
    m = db().execute("SELECT * FROM musteri WHERE id = ?", (request.args.get("musteri", 0, int),)).fetchone()
    if m:  # müşteri kartından gelindi
        t.update(musteri=m["ad"], **{a: m[a] for a in ("adres", "yetkili", "telefon")})
    if request.method == "POST":
        try:
            tid = teklif.kaydet(db(), request.form)
            session["hazirlayan"] = request.form.get("hazirlayan", "")[:60]
            return _teklif_kaydedildi(tid)
        except Hata as e:
            flash(str(e), "hata")
            t = _teklif_formdan(request.form)
    return _teklif_form(t, "Yeni teklif")


@app.route("/teklif/<int:tid>/duzenle", methods=["GET", "POST"])
def teklif_duzenle(tid):
    t = teklif.oku(db(), tid) or abort(404)
    if t["durum"] != "acik":
        flash("Yalnızca bekleyen teklifler düzenlenebilir.", "hata")
        return redirect(url_for("teklif_detay", tid=tid))
    baslik = f"{t['no']} düzenle"
    t["kalemler"], t["iskonto"] = [_yazilir(k) for k in t["kalemler"]], bicim(t["iskonto"]) if t["iskonto"] else ""
    if request.method == "POST":
        try:
            teklif.kaydet(db(), request.form, tid)
            return _teklif_kaydedildi(tid)
        except Hata as e:
            flash(str(e), "hata")
            t = _teklif_formdan(request.form)
    return _teklif_form(t, baslik, tid)


@app.get("/teklif/<int:tid>")
def teklif_detay(tid):
    t = teklif.oku(db(), tid) or abort(404)
    f = fiyat.Fiyatlar(db())
    degisen = [k for k in t["kalemler"] if not k["elle"] and k["endeks"]
               and (y := f.birim(k["endeks"], t["odeme"], k["grup"])) is not None and fiyat.d(k["birim_fiyat"]) != y]
    return render_template("teklif_detay.html", t=t, odeme=fiyat.ODEME, durumlar=teklif.DURUM,
                           degisen=len(degisen) if t["durum"] == "acik" else 0, kur=float(f.kur),
                           asamalar=_form_verisi()["asamalar"])


@app.post("/teklif/<int:tid>/siparis")
def teklif_siparis(tid):
    """Teklifi tek tuşla siparişe (iş emrine) çevirir; ürünler o anda kullanılabilir stoktan düşer."""
    t = teklif.oku(db(), tid) or abort(404)
    if not t["is_acilabilir"]:
        raise Hata("Bu teklif zaten siparişe dönüştürülmüş ya da olumsuz.")
    al = lambda a: [str(k[a] if k[a] is not None else "") for k in t["kalemler"]]
    is_id = isler.is_kaydet(db(), MultiDict([
        *((a, t[a] or "") for a in ("musteri", "yetkili", "telefon", "notlar")),
        ("termin", request.form.get("termin", "")), *(("asama", a) for a in request.form.getlist("asama")),
        *((ad, x) for ad, a in dict(urun_id="urun_id", kalem_ad="ad", adet="adet", birim_miktar="birim_miktar",
                                    birim="birim", aciklama="aciklama", kesim="kesim", olcu="olcu").items() for x in al(a))]),
        teklif_id=tid)
    flash("Teklif siparişe dönüştü, ürünler kullanılabilir stoktan düşüldü.", "tamam")
    azalan = db().execute("SELECT kod, kullanilabilir FROM stok WHERE azalan AND id IN "
                          "(SELECT urun_id FROM is_kalem WHERE is_id = ?) ORDER BY kullanilabilir", (is_id,)).fetchall()
    if azalan:
        flash("Stok azaldı: " + ", ".join(f"{u['kod']} ({bicim(u['kullanilabilir'])})" for u in azalan[:6])
              + (f" ve {len(azalan) - 6} ürün daha" if len(azalan) > 6 else ""), "stok")
    return redirect(url_for("is_detay", is_id=is_id))


@app.get("/teklif/<int:tid>/yazdir")
def teklif_yazdir(tid):
    return render_template("teklif_yazdir.html", t=teklif.oku(db(), tid) or abort(404), odeme=fiyat.ODEME,
                           logo=LOGO.exists(), metin={a: _ayar(a) for a in ("unvan", "iletisim", "banka", "teklif_not")})


@app.get("/teklif/<int:tid>/fatura")
def teklif_fatura(tid):
    t = teklif.oku(db(), tid) or abort(404)
    return send_file(excel.fatura(t), as_attachment=True, download_name=f"{t['no']}-fatura.xlsx")


@app.post("/teklif/<int:tid>/durum")
def teklif_durum(tid):
    teklif.durum_degistir(db(), tid, request.form.get("durum"))
    flash("Teklif durumu değiştirildi.", "tamam")
    return redirect(url_for("teklif_detay", tid=tid))


@app.get("/api/kesim")
def api_kesim():
    u = db().execute("SELECT * FROM urun WHERE id = ?", (request.args.get("urun", type=int) or 0,)).fetchone()
    try:
        olcu, boy = kesim.coz(request.args.get("olcu", "")), kesim.boy_mm(u)
        if request.args.get("boy", "").strip():
            boy = kesim.olcu_mm(kesim.olcu_coz(request.args["boy"], u, "Satır")[0]) or boy
        return jsonify({**kesim.plan(olcu, boy), "boy_mm": boy})
    except Hata as e:
        return jsonify(hata=str(e))


# ---------- fiyatlar ----------
@app.get("/fiyatlar")
def fiyatlar():
    q = request.args.get("q", "").strip()
    f = fiyat.Fiyatlar(db())
    aranan = sade(q).split()
    return render_template(
        "fiyatlar.html", f=f, odeme=fiyat.ODEME, q=q, tl={k: f.kod_tl(k) for k in f.kodlar},
        liste=[(k, v, [f.birim(k, o) for o in range(5)]) for k, v in sorted(f.liste.items())
               if all(a in sade(k) for a in aranan)],
        oran_ad=fiyat.ORAN_AD,
        fiyatsiz=[dict(u) for u in db().execute("SELECT id, kod, ad, endeks FROM stok ORDER BY kod")
                  if f.birim(u["endeks"]) is None], ozgul=float(_ayar("ozgul", OZGUL)))


@app.post("/fiyatlar/kur")
def fiyat_kur():
    with islem(db()) as d:
        fiyat.kur_yaz(d, request.form.get("kur"))
    flash("Dolar kuru değişti, bütün fiyatlar güncellendi.", "tamam")
    return redirect(_geri() if request.form.get("geri") else url_for("fiyatlar"))


@app.post("/fiyatlar/oran")
def fiyat_oran():
    oranlar = {a: [sayi(request.form.get(f"{a}_{i}"), "Oran", 0) for i in range(5)] for a in fiyat.ORAN_BOS}
    with islem(db()) as d:
        fiyat.oran_yaz(d, oranlar)
        ozgul = sayi(request.form.get("ozgul"), "Sac özgül ağırlığı", OZGUL)
        if not 1 <= ozgul <= 25:
            raise Hata("Sac özgül ağırlığı 1 ile 25 arasında olmalı.")
        fiyat.ayar_yaz(d, "ozgul", ozgul)
    flash("Oranlar kaydedildi.", "tamam")
    return redirect(url_for("fiyatlar"))


@app.post("/fiyatlar/kod")
def fiyat_kod():
    eski = request.values.get("eski") or None
    if request.values.get("sil"):
        with islem(db()) as d:
            if d.execute("SELECT 1 FROM fiyat_kod WHERE baz = ?", (eski,)).fetchone() or d.execute(
                    "SELECT 1 FROM urun WHERE aktif = 1 AND endeks = ?", (eski,)).fetchone():
                raise Hata(f"{eski} kullanılıyor, silinemez.")
            d.execute("DELETE FROM fiyat_kod WHERE kod = ?", (eski,))
    else:
        fiyat.kod_kaydet(db(), request.form, eski)
    flash("Fiyat kodu kaydedildi." if not request.values.get("sil") else "Fiyat kodu silindi.", "tamam")
    return redirect(url_for("fiyatlar") + "#kodlar")


@app.post("/fiyatlar/kodlar")
def fiyat_kodlar():
    n = fiyat.kodlar_kaydet(db(), request.form)
    flash(f"{n} fiyat kodu kaydedildi." if n else "Değişen satır yok.", "tamam")
    return redirect(url_for("fiyatlar") + "#kodlar")


@app.post("/fiyatlar/liste")
def fiyat_liste():
    n = fiyat.liste_kaydet(db(), request.form)
    flash(f"{n} liste fiyatı kaydedildi." if n else "Değişen satır yok.", "tamam")
    return redirect(url_for("fiyatlar", q=request.form.get("q") or None) + "#liste")


@app.get("/fiyatlar/excel")
def fiyat_excel():
    return send_file(excel.fiyat_disa_aktar(db()), as_attachment=True,
                     download_name=f"fiyatlar-{date.today().isoformat()}.xlsx")


@app.post("/fiyatlar/excel")
def fiyat_excel_yukle():
    dosya = request.files.get("dosya")
    if not dosya or not dosya.filename:
        raise Hata("Önce bir Excel dosyası seçin.")
    yedekle("fiyat-oncesi.db")
    f = excel.fiyat_ice_aktar(db(), dosya.stream)
    flash(f"Fiyatlar güncellendi: {len(f['liste'])} liste fiyatı, {len(f['kodlar'])} fiyat kodu"
          + (", iskonto oranları" if f["oran"] else "") + (", dolar kuru" if f["kur"] else "") + ".", "tamam")
    if f["atlanan"]:
        flash(f"{len(f['atlanan'])} satır alınmadı (kod SP, SB, SDM ile başlamalı, fiyat sayı olmalı): "
              + ", ".join(f["atlanan"][:8]), "hata")
    return redirect(url_for("fiyatlar") + "#liste")


@app.post("/fiyatlar/zam")
def fiyat_zam():
    n = fiyat.liste_zam(db(), request.form.get("grup"), request.form.get("yuzde"))
    flash(f"{n} liste fiyatı değişti.", "tamam")
    return redirect(url_for("fiyatlar") + "#liste")


# ---------- eksikler ----------
@app.get("/eksikler")
def eksik_listesi():
    eksik, urunler = isler.eksikler(db()), {}
    for k in db().execute(
            "SELECT k.id kalem, k.urun_id, i.id, i.no, i.musteri, i.termin, i.acil, s.kod, s.ad, s.mevcut, s.yolda, "
            "s.birim, s.birim_miktar FROM is_kalem k JOIN is_emri i ON i.id = k.is_id JOIN stok s ON s.id = k.urun_id "
            f"WHERE k.id IN ({','.join(map(str, eksik))}) ORDER BY i.acil DESC, i.id"):
        u = urunler.setdefault(k["urun_id"], {**dict(k), "isler": [], "eksik": 0})
        u["isler"].append({**dict(k), "eksik": eksik[k["kalem"]]})
        u["eksik"] = round(u["eksik"] + eksik[k["kalem"]], 4)
    yolda = db().execute("SELECT t.*, u.kod, u.ad FROM tedarik t JOIN urun u ON u.id = t.urun_id "
                         "WHERE t.geldi IS NULL ORDER BY t.beklenen = '', t.beklenen, t.id").fetchall()
    return render_template("eksikler.html", urunler=list(urunler.values()), yolda=yolda)


@app.post("/eksikler/<int:urun_id>/siparis")
def tedarik_ac(urun_id):
    isler.tedarik_ac(db(), urun_id, request.form)
    flash("Tedarikçi siparişi kaydedildi.", "tamam")
    return redirect(url_for("eksik_listesi"))


@app.post("/tedarik/<int:tedarik_id>")
def tedarik_islem(tedarik_id):
    if request.form.get("is") == "sil":
        with islem(db()) as d:
            d.execute("DELETE FROM tedarik WHERE id = ? AND geldi IS NULL", (tedarik_id,))
        flash("Tedarikçi siparişi silindi.", "tamam")
    else:
        isler.tedarik_geldi(db(), tedarik_id, request.form.get("miktar"))
        flash("Gelen ürün stoğa eklendi.", "tamam")
    return redirect(url_for("eksik_listesi"))


@app.get("/diger")
def diger():
    return render_template("diger.html")


# ---------- diğer ----------
@app.get("/saglik")
def saglik():
    return jsonify(uygulama="istakip", surum=__version__)


@app.get("/manifest.webmanifest")
def manifest():
    return jsonify(name="İş Takip", short_name="İş Takip", start_url="/", display="standalone",
                   background_color="#f2f2f7", theme_color="#f2f2f7",
                   icons=[dict(src=url_for("static", filename=f"ikon-{b}.png"), sizes=f"{b}x{b}",
                               type="image/png") for b in (192, 512)])


def arka_plan():
    """Excel'den ilk kart açılışı, günlük yedek ve güncelleme kontrolü; gece 02-05 arası otomatik güncelleme."""
    global _sayac
    son_kontrol = 0.0
    while True:
        try:
            with closing(baglan()) as d:
                if excel.otomatik(d):
                    _sayac += 1  # açık sayfalar yenilensin
        except Exception:
            app.logger.exception("Excel kendiliğinden aktarılamadı")
        try:
            yedekle()
        except (OSError, sqlite3.Error) as e:
            app.logger.error("Yedek alınamadı: %s", e)
        if ayar.KURULU and time.monotonic() - son_kontrol > 4 * 3600 or not son_kontrol:
            son_kontrol = time.monotonic()
            if ayar.KURULU:
                guncelleme.kontrol()
        d, c = guncelleme.durum(), ayar.oku()
        if (ayar.KURULU and c["otomatik_guncelle"] and 2 <= datetime.now().hour < 5 and d.get("yeni")
                and d["yeni"] != d.get("atla")):
            (ayar.VERI / "guncelle.istek").write_text("oto", encoding="utf-8")
        time.sleep(1800)
