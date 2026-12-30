"""Flask uygulaması."""
import hashlib
import hmac
import ipaddress
import re
import secrets
import sqlite3
import threading
import time
from datetime import date, datetime, timedelta

from flask import (Flask, abort, flash, g, jsonify, redirect, render_template, request, send_file,
                   session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from . import __version__, ayar, excel, guncelleme, isler
from .db import Hata, baglan, bicim, hazirla, islem, sade, sayi, yedekle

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


@app.template_filter("tarih")
def _tarih(m):
    if not m:
        return ""
    aylar = "Oca Şub Mar Nis May Haz Tem Ağu Eyl Eki Kas Ara".split()
    d = datetime.strptime(m[:10], "%Y-%m-%d")
    return f"{d.day} {aylar[d.month - 1]}" + (f" {d.year}" if d.year != date.today().year else "") + \
        (f" {m[11:16]}" if len(m) > 10 else "")


def _ayar(anahtar, varsayilan=""):
    r = db().execute("SELECT deger FROM ayar WHERE anahtar = ?", (anahtar,)).fetchone()
    return r[0] if r else varsayilan


def _sayilar():
    r = db().execute(
        "SELECT COALESCE(SUM(durum='bekliyor'),0) bekliyor, COALESCE(SUM(durum='uretimde'),0) uretimde, "
        "COALESCE(SUM(durum='hazir'),0) hazir, COALESCE(SUM(durum IN ('bekliyor','uretimde') AND termin<>'' "
        "AND termin < ?),0) geciken FROM is_emri", (date.today().isoformat(),)).fetchone()
    azalan = db().execute("SELECT COUNT(*) FROM stok WHERE azalan").fetchone()[0]
    return {**dict(r), "acik": r["bekliyor"] + r["uretimde"], "azalan": azalan}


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
        urun_var=db().execute("SELECT 1 FROM urun LIMIT 1").fetchone())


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
                personel=[p[0] for p in db().execute("SELECT ad FROM personel ORDER BY ad")])


def _formdan(f):
    """Hatalı gönderimde yazılanlar kaybolmasın diye formu geri doldurur."""
    k = zip(f.getlist("urun_id"), f.getlist("kalem_ad"), f.getlist("adet"), f.getlist("aciklama"))
    return dict(musteri=f.get("musteri"), yetkili=f.get("yetkili"), telefon=f.get("telefon"),
                sorumlu=f.get("sorumlu"), termin=f.get("termin"), acil=f.get("acil"), notlar=f.get("notlar"),
                kalemler=[dict(urun_id=a, ad=b, adet=c, aciklama=d) for a, b, c, d in k],
                asamalar=[dict(ad=a) for a in f.getlist("asama")])


@app.route("/isler/yeni", methods=["GET", "POST"])
def is_yeni():
    i = None
    if request.method == "POST":
        try:
            yeni = isler.is_kaydet(db(), request.form)
            flash("İş emri oluşturuldu.", "tamam")
            return redirect(url_for("is_detay", is_id=yeni))
        except Hata as e:
            flash(str(e), "hata")
            i = _formdan(request.form)
    return render_template("is_form.html", i=i, konum=0, baslik="Yeni iş emri", **_form_verisi())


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
        for k in i["kalemler"]:
            k["adet"] = bicim(k["adet"])
    return render_template("is_form.html", i=i, konum=konum, baslik=baslik, is_id=is_id, **_form_verisi())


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


@app.get("/stok")
def stok_listesi():
    q, azalan = request.args.get("q", "").strip(), request.args.get("s") == "azalan"
    sayfa = max(1, min(request.args.get("p", 1, type=int), 10 ** 6))
    kosul, p = ["1"], []
    if azalan:
        kosul.append("azalan")
    for kelime in sade(q).split():
        kosul.append("instr(arama, ?)")
        p.append(kelime)
    k = " AND ".join(kosul)
    toplam = db().execute(f"SELECT COUNT(*) FROM stok WHERE {k}", p).fetchone()[0]
    urunler = db().execute(f"SELECT * FROM stok WHERE {k} ORDER BY azalan DESC, kod LIMIT ? OFFSET ?",
                           (*p, SAYFA, (sayfa - 1) * SAYFA)).fetchall()
    return render_template("stok.html", urunler=urunler, q=q, azalan=azalan, sayfa=sayfa, toplam=toplam,
                           sayfa_sayisi=max(1, -(-toplam // SAYFA)))


@app.route("/stok/yeni", methods=["GET", "POST"])
@app.route("/stok/<int:urun_id>/duzenle", methods=["GET", "POST"])
def urun_form(urun_id=None):
    u = None
    if urun_id:
        u = db().execute("SELECT * FROM stok WHERE id = ?", (urun_id,)).fetchone() or abort(404)
        u = {**dict(u), "birim_miktar": bicim(u["birim_miktar"]), "kritik": bicim(u["kritik"])}
    if request.method == "POST":
        try:
            yeni = isler.urun_kaydet(db(), request.form, urun_id)
            flash("Ürün kaydedildi.", "tamam")
            return redirect(url_for("urun_detay", urun_id=yeni))
        except Hata as e:
            flash(str(e), "hata")
            u = request.form
    return render_template("urun_form.html", u=u, urun_id=urun_id)


@app.get("/stok/<int:urun_id>")
def urun_detay(urun_id):
    u = db().execute("SELECT * FROM stok WHERE id = ?", (urun_id,)).fetchone() or abort(404)
    hareketler = db().execute("SELECT * FROM stok_hareket WHERE urun_id = ? ORDER BY id DESC LIMIT 100",
                              (urun_id,)).fetchall()
    acik = db().execute(
        "SELECT i.id, i.no, i.musteri, SUM(k.adet) adet FROM is_kalem k JOIN is_emri i ON i.id = k.is_id "
        "WHERE k.urun_id = ? AND i.durum IN ('bekliyor','uretimde') GROUP BY i.id", (urun_id,)).fetchall()
    return render_template("urun_detay.html", u=u, hareketler=hareketler, acik=acik)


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


@app.get("/stok/excel")
def stok_excel():
    return send_file(excel.disa_aktar(db()), as_attachment=True,
                     download_name=f"stok-{date.today().isoformat()}.xlsx")


def _ara(tablo, alanlar, sinir=12):
    kelimeler = sade(request.args.get("q", "")).split()[:6]
    if not kelimeler:
        return jsonify([])
    kosul = " AND ".join(["instr(arama, ?)"] * len(kelimeler))
    return jsonify([dict(r) for r in db().execute(
        f"SELECT {alanlar} FROM {tablo} WHERE {kosul} ORDER BY instr(arama, ?), arama LIMIT {sinir}",
        (*kelimeler, kelimeler[0]))])


@app.get("/api/urunler")
def api_urunler():
    return _ara("stok", "id, kod, ad, kullanilabilir")


@app.get("/api/musteriler")
def api_musteriler():
    return _ara("musteri", "ad, yetkili, telefon, adres")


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
    o = excel.ice_aktar(db(), dosya.stream)
    flash(f"Aktarıldı: {o['yeni_urun']} yeni ürün, {o['guncel_urun']} güncellenen ürün, "
          f"{o['stok']} stok sayımı, {o['yeni_musteri']} yeni müşteri, {o['personel']} personel"
          + (f". {o['atlanan']} satır eksik veya hatalı olduğu için atlandı" if o["atlanan"] else "") + ".",
          "tamam")
    if o["cakisan"]:
        flash("Aynı stok kodu farklı ürünlerde kullanılmış, yalnızca ilki alındı. Alınmayanlar: "
              + ", ".join(o["cakisan"][:10]), "hata")
    return redirect(url_for("ayarlar"))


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
    """Günlük yedek ve güncelleme kontrolü; gece 02-05 arası otomatik güncelleme."""
    son_kontrol = 0.0
    while True:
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
