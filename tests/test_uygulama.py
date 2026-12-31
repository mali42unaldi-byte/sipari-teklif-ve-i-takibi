import os
import re
import sys
import tempfile
from io import BytesIO
from pathlib import Path

import openpyxl
import pytest

os.environ["ISTAKIP_VERI"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from istakip import ayar, db as vt, excel, fiyat, kesim, web  # noqa: E402


@pytest.fixture
def c():
    for d in ayar.VERI.glob("istakip.db*"):
        d.unlink()
    ayar.json_yaz(ayar.CONFIG, {})
    web._denemeler.clear()
    web.olustur()
    with web.app.test_client() as istemci:
        yield Istemci(istemci)


class Istemci:
    def __init__(self, c):
        self.c, self.get = c, c.get

    def post(self, yol, **veri):
        sayfa = self.c.get("/giris", follow_redirects=True).get_data(as_text=True)
        veri["_csrf"] = re.search(r'data-csrf="(\w+)"', sayfa)[1]
        return self.c.post(yol, data=veri, follow_redirects=True)

    def urun(self, kod="SP1", mevcut="10", kritik="3"):
        self.post("/stok/yeni", kod=kod, ad=f"{kod} Profil", birim="m", birim_miktar="6", mevcut=mevcut,
                  kritik=kritik)
        return self.stok(kod)["id"]

    def stok(self, kod="SP1"):
        d = vt.baglan()
        try:
            return dict(d.execute("SELECT * FROM stok WHERE kod = ?", (kod,)).fetchone())
        finally:
            d.close()

    def is_ac(self, urun_id, adet="4", **ek):
        r = self.post("/isler/yeni", **{**dict(musteri="Deneme A.Ş.", urun_id=[urun_id], kalem_ad=["x"],
                                               adet=[adet], aciklama=[""], birim_miktar=[""],
                                               birim=[""], kesim=[""], asama=["Kesim", "Kaynak"]), **ek})
        return int(r.request.path.rsplit("/", 1)[1])


def test_stok_akisi_ve_asamalar(c):
    u = c.urun()
    i = c.is_ac(u)
    s = c.stok()
    assert (s["mevcut"], s["ayrilan"], s["kullanilabilir"], s["azalan"]) == (10, 4, 6, 0)
    for konum, beklenen in enumerate(["Kesim", "Kaynak", "Hazır"]):
        r = c.post(f"/isler/{i}/asama", hedef=konum + 1, konum=konum)
        assert beklenen in r.get_data(as_text=True)
    s = c.stok()
    assert (s["mevcut"], s["ayrilan"]) == (6, 0)
    assert c.get("/api/durum").json["hazir"][0][0] == i
    # eski sayfadan ikinci tıklama aşama atlatmaz
    assert "başka biri" in c.post(f"/isler/{i}/asama", hedef=3, konum=2).get_data(as_text=True)
    c.post(f"/isler/{i}/asama", hedef=4, konum=3)
    assert c.stok()["mevcut"] == 6
    # geri alınca iade, iptal edince serbest
    c.post(f"/isler/{i}/asama", hedef=1, konum=4)
    assert (c.stok()["mevcut"], c.stok()["ayrilan"]) == (10, 4)
    c.post(f"/isler/{i}/iptal")
    assert (c.stok()["mevcut"], c.stok()["ayrilan"]) == (10, 0)
    c.post(f"/isler/{i}/ac")
    assert c.stok()["ayrilan"] == 4


def test_azalan_bildirimi(c):
    u = c.urun()
    assert c.get("/api/durum").json["azalan"] == []
    c.is_ac(u, "7")  # kullanılabilir 3 = kritik seviye
    assert c.get("/api/durum").json["azalan"][0][0] == u
    c.post(f"/stok/{u}/hareket", tur="giris", miktar="1,5")
    assert c.get("/api/durum").json["azalan"] == []
    c.is_ac(u, "50")
    assert "Stok eksik" in c.get("/isler").get_data(as_text=True)


def test_tum_sayfalar_acilir(c):
    u = c.urun()
    i = c.is_ac(u, acil="1", termin="2020-01-01", notlar="<script>x</script>", telefon="0332 000")
    for yol in ["/", "/ekran", "/isler", "/isler?g=pano", "/isler?s=geciken", "/isler?s=teslim&q=ş", "/isler/yeni",
                f"/isler/{i}", f"/isler/{i}/duzenle", f"/isler/{i}/yazdir", "/stok", "/stok?s=azalan&p=9",
                "/teklif", "/musteriler", "/musteriler?q=a&p=2", "/musteriler/yeni", "/takimlar", "/takimlar/yeni", "/stok/sayim", "/stok?o=4", "/stok?g=sac", "/stok/yeni?g=sac", "/stok/excel?g=sac", "/fiyatlar/excel", "/teklif?s=tumu&q=a", "/teklif/yeni", "/fiyatlar", "/eksikler", "/diger", "/isler?s=eksik",
                f"/api/kesim?olcu=1500x2&urun={u}", "/stok/yeni", f"/stok/{u}", f"/stok/{u}/duzenle", "/ayarlar", "/stok/excel", "/ayarlar/yedek",
                "/saglik", "/manifest.webmanifest", "/api/urunler?q=pro", "/api/musteriler?q=deneme as"]:
        r = c.get(yol)
        assert r.status_code == 200, yol
        assert r.mimetype != "text/html" or b"<script>x" not in r.data
    assert c.get("/isler/999").status_code == 404
    assert "Gecikti" in c.get("/isler").get_data(as_text=True)


def test_duzenleme_kurallari(c):
    u = c.urun()
    i = c.is_ac(u)
    c.post(f"/isler/{i}/duzenle", musteri="Yeni", urun_id=[u, ""], kalem_ad=["x", "Serbest ürün"], adet=["2", "1"],
           aciklama=["", ""], birim_miktar=["", ""], birim=["", ""], kesim=["", ""], asama=["Boya"])
    assert c.stok()["ayrilan"] == 2
    sayfa = c.get(f"/isler/{i}").get_data(as_text=True)
    assert "Serbest ürün" in sayfa and "Boya" in sayfa and "Kaynak" not in sayfa
    r = c.post("/isler/yeni", musteri="Kayıp Olmasın", urun_id=[u], kalem_ad=["x"], adet=["abc"], aciklama=[""],
               birim_miktar=[""], birim=[""], kesim=[""])
    assert "Kayıp Olmasın" in r.get_data(as_text=True)
    c.post(f"/isler/{i}/asama", hedef=2, konum=0)
    assert "düzenlenebilir" in c.get(f"/isler/{i}/duzenle", follow_redirects=True).get_data(as_text=True)
    assert "Ürün silindi" in c.post(f"/stok/{u}/sil").get_data(as_text=True)


def test_acik_iste_kullanilan_urun_silinmez(c):
    u = c.urun()
    c.is_ac(u)
    assert "açık bir iş emrinde" in c.post(f"/stok/{u}/sil").get_data(as_text=True)
    assert c.stok()


def _kitap():
    k = openpyxl.Workbook()
    s = k.active
    b = ["Stok Kodu", "Ürün Açıklaması", "Adet", "Birim/Adet", "Birim", "Fiyat Endeksi"]
    for r in [b, ["FORM", "Giriş formu", 1, 1, "kg", "x"], b, [2006, "Kürek 6 mm", 1, 71.5, "KG", "KRK6"],
              ["SP30402 İZLİ ", "30x40  Profil", 1, 6, "mt", "SP"], ["#N/A", "Bozuk", 1, 1, "kg", "x"],
              ["2006 ", "Başka ürün", 1, 1, "kg", "x"]]:
        s.append(r)
    m = k.create_sheet("M")
    for r in [["Firma Adı-Ünvanı", "Adres", "İlçe", "İl", "Yetkili Kişi", "Telefon"],
              ["ÇELİK LTD.", "Sanayi", None, "KONYA", "Ali", 332], ["Çelik  Ltd.", None, None, None, None, None]]:
        m.append(r)
    p = k.create_sheet("P")
    for r in [["Çalışan Listesi"], ["Kişi Bir"], ["Kişi İki"]]:
        p.append(r)
    d = BytesIO()
    k.save(d)
    d.seek(0)
    return d


def test_excel_aktarma_ve_stok_listesi_gidis_donus(c):
    for beklenen in ("2 yeni ürün, 0 güncellenen", "0 yeni ürün, 2 güncellenen"):
        r = c.post("/ayarlar/excel", dosya=(_kitap(), "a.xlsx")).get_data(as_text=True)
        assert beklenen in r and "1 satır" in r and "2006 (Başka ürün)" in r
    assert c.stok("2006")["ad"] == "Kürek 6 mm"
    assert c.stok("2006")["birim"] == "kg" and c.stok("SP30402 İZLİ")["birim_miktar"] == 6
    assert len(c.get("/api/musteriler?q=celik").json) == 1
    k = openpyxl.load_workbook(BytesIO(c.get("/stok/excel").data))
    s = k.active
    assert s["A2"].value == "2006"
    s["F2"], s["G2"] = 25, 5
    d = BytesIO()
    k.save(d)
    d.seek(0)
    c.post("/ayarlar/excel", dosya=(d, "b.xlsx"))
    assert (c.stok("2006")["mevcut"], c.stok("2006")["kritik"]) == (25, 5)
    assert "okunamadı" in c.post("/ayarlar/excel", dosya=(BytesIO(b"zz"), "c.xlsx")).get_data(as_text=True)


def test_guvenlik(c):
    u = c.urun()
    for belirtec in ("", "-", "yanlis"):
        c.c.post(f"/stok/{u}/hareket", data=dict(tur="giris", miktar="5", _csrf=belirtec))
    assert c.stok()["mevcut"] == 10
    assert c.get("/", headers={"Host": "kotu.example.com"}).status_code == 400
    assert c.get("/", headers={"Host": "192.168.1.20:5000"}).status_code == 200
    r = c.c.post(f"/stok/{u}/hareket", data=dict(tur="giris", miktar="1", geri="//kotu.example.com", _csrf=re.search(
        r'data-csrf="(\w+)"', c.get("/").get_data(as_text=True))[1]))
    assert r.location == "/"


def test_sifre(c):
    c.post("/ayarlar/sifre", yeni="gizli-1")
    assert c.get("/").status_code == 200
    diger = Istemci(web.app.test_client())
    assert diger.get("/").location == "/giris" and diger.get("/api/durum").status_code == 401
    diger.post("/giris", sifre="yanlış")
    assert diger.get("/").status_code == 302
    diger.post("/giris", sifre="gizli-1")
    assert diger.get("/").status_code == 200
    c.post("/ayarlar/sifre", eski="gizli-1", yeni="gizli-2")
    assert diger.get("/").status_code == 302  # şifre değişince diğer oturumlar düşer
    for _ in range(6):
        diger.post("/giris", sifre="x")
    diger.post("/giris", sifre="gizli-2")
    assert diger.get("/").status_code == 302


@pytest.mark.parametrize("m,d", [("1,5", 1.5), ("1.5", 1.5), ("1.250", 1250), ("0.125", 0.125), ("1.250,5", 1250.5)])
def test_sayi(m, d):
    assert vt.sayi(m) == d
    assert vt.sayi(vt.bicim(d)) == d


@pytest.mark.parametrize("m", ["", "abc", "1e9", "nan", "--1", "9999999999"])
def test_sayi_hatali(m):
    with pytest.raises(vt.Hata):
        vt.sayi(m)


def test_arama_turkce():
    assert vt.sade("ÇIĞIR İŞ Ünlü") == "cigir is unlu"
    assert vt.kod_duzelt("döner ı") == "DÖNER I"


def _fiyat_kur(c):
    d = vt.baglan()
    fiyat.kur_yaz(d, 40)
    fiyat.oran_yaz(d, dict(profil=[20, 15, 10, 5, 0], sdm=[30] * 5, vade=[0, 5, 5, 5, 5]))
    d.executemany("INSERT INTO fiyat_kod (kod, ad, baz, carpan, dolar, tl) VALUES (?,?,?,?,?,?)", [
        ("SC4", "Sac", None, 1, 0.5, 0), ("KRK6", "Kürek", "SC4", 1, 0, 10), ("KPC", "Lazer", "KRK6", 100, 0, 0)])
    d.execute("INSERT INTO liste_fiyat VALUES ('SP505015', 100.10)")
    d.close()


def _teklif(c, satirlar, **ek):
    alan = dict(kod_giris="", urun_id="", kalem_ad="x", adet="1", birim_miktar="", birim="", birim_fiyat="10", elle="0",
                tevkifatli="1", aciklama="", kesim="", olcu="")
    veri = {a: [{**alan, **s}[a] for s in satirlar] for a in alan}
    r = c.post("/teklif/yeni", **{**dict(musteri="Deneme A.Ş.", opsiyon="2030-01-01", odeme="0", tevkifat="0"),
                                  **veri, **ek})
    return r


def test_fiyat_hesabi(c):
    _fiyat_kur(c)
    d = vt.baglan()
    f = fiyat.Fiyatlar(d)
    assert f.hepsi("SC4") == [20.0, 21.0, 22.05, 23.16, 24.32]  # her vade üst üste %5, kuruş yukarı
    assert f.hepsi("KRK6")[0] == 30 and f.hepsi("KPC")[0] == 3000
    assert f.hepsi("SP505015") == [80.08, 85.09, 90.09, 95.1, 100.1]
    assert f.birim("YOK") is None and f.birim("SP999") is None
    fiyat.liste_zam(d, "SP", "10")
    assert fiyat.Fiyatlar(d).liste["SP505015"] == 110.11
    d.close()
    c.post("/fiyatlar/kur", kur="60")
    d = vt.baglan()
    assert fiyat.Fiyatlar(d).hepsi("SC4")[0] == 30
    d.close()
    assert "geri dönüyor" in c.post("/fiyatlar/kod", eski="SC4", kod="SC4", ad="Sac", baz="KPC").get_data(as_text=True)
    assert "kullanılıyor" in c.post("/fiyatlar/kod", eski="SC4", sil="1").get_data(as_text=True)


def test_teklif_toplam_excel_gibi():
    k = [dict(adet=2, birim_miktar=50, birim_fiyat=40.5, tevkifatli=1),
         dict(adet=1, birim_miktar=6, birim_fiyat=100, tevkifatli=0)]
    h = {a: float(x) for a, x in fiyat.toplam(k, 100, 50).items()}
    assert h == dict(ara=4650, iskonto=100, net=4550, kdv=910, tevkifat=405, genel=5055)


def test_tekliften_is_emrine(c):
    _fiyat_kur(c)
    c.post("/stok/yeni", kod="SP505015", ad="50x50 Profil", birim="m", birim_miktar="6", mevcut="1", endeks="SP505015")
    u = c.stok("SP505015")["id"]
    assert c.get("/api/urunler?q=505015").json[0]["fiyatlar"][0] == 80.08
    r = _teklif(c, [dict(urun_id=u, adet="3", birim_fiyat="80,08", kesim="1500 x 2, 850x4mm"),
                    dict(kalem_ad="Özel sac kesim", birim="kg", birim_miktar="12,5", birim_fiyat="60")])
    s = r.get_data(as_text=True)
    assert "2.629,73" in s and "1500x2, 850x4" in s  # (3*6*80,08 + 750) * 1,2
    tid = int(r.request.path.rsplit("/", 1)[1])
    assert "sonradan değişti" not in s
    c.post("/fiyatlar/liste", kod="SP505015", fiyat="200", eski="100,1")
    assert "sonradan değişti" in c.get(f"/teklif/{tid}").get_data(as_text=True)
    for yol in ("duzenle", "yazdir", "fatura"):
        assert c.get(f"/teklif/{tid}/{yol}").status_code == 200
    f = openpyxl.load_workbook(BytesIO(c.get(f"/teklif/{tid}/fatura").data)).active
    assert [h.value for h in f[2]] == ["P505015", "x", 18, 80.08, 20, None]
    form = c.get(f"/isler/yeni?teklif={tid}").get_data(as_text=True)
    assert "1500x2, 850x4" in form and 'value="12,5"' in form
    ortak = dict(teklif=tid, musteri="Deneme A.Ş.", urun_id=[u], kalem_ad=["x"], adet=["3"], birim_miktar=["6"],
                 birim=["m"], aciklama=[""], kesim=["1500x2, 850x4"], asama=["Testere Kesim"])
    r = c.post("/isler/yeni", **ortak)
    s = r.get_data(as_text=True)
    assert "Stokta yok: 2 adet eksik" in s and "2 boydan" in s
    assert "Onaylandı" in c.get(f"/teklif/{tid}").get_data(as_text=True)
    assert "açılamaz" in c.post("/isler/yeni", **ortak).get_data(as_text=True)
    assert "düzenlenebilir" in c.get(f"/teklif/{tid}/duzenle", follow_redirects=True).get_data(as_text=True)


def test_teklif_hatalari(c):
    for satir, ek, hata in [(dict(birim_fiyat=""), {}, "birim fiyat"), (dict(kesim="abc"), {}, "anlaşılamadı"),
                            (dict(kesim="7000x1"), {}, "çıkmaz"), ({}, dict(iskonto="99"), "İskonto"),
                            ({}, dict(tevkifat="7"), "tevkifat")]:
        s = _teklif(c, [satir], **ek).get_data(as_text=True)
        assert hata in s and "Yeni teklif" in s, hata


def test_eksikler_sirayla_dagitilir(c):
    u = c.urun(mevcut="5", kritik="0")
    ilk, ikinci = c.is_ac(u, "4"), c.is_ac(u, "3", musteri="İkinci")
    s = c.get("/eksikler").get_data(as_text=True)
    assert f"/isler/{ikinci}" in s and f"/isler/{ilk}" not in s  # ilk işe yetiyor
    s = c.get("/isler?s=eksik").get_data(as_text=True)
    assert f"/isler/{ikinci}" in s and f'/isler/{ilk}"' not in s
    c.post(f"/eksikler/{u}/siparis", miktar="10", tedarikci="Örnek Metal", beklenen="2030-01-01")
    assert "Yeterli miktar" in c.get("/eksikler").get_data(as_text=True) and c.stok()["yolda"] == 10
    d = vt.baglan()
    t = d.execute("SELECT id FROM tedarik").fetchone()[0]
    d.close()
    c.post(f"/tedarik/{t}", miktar="4")
    assert (c.stok()["mevcut"], c.stok()["yolda"]) == (9, 6)
    assert "eksik olan sipariş yok" in c.get("/eksikler").get_data(as_text=True)
    c.post(f"/tedarik/{t}", miktar="6")
    assert (c.stok()["mevcut"], c.stok()["yolda"]) == (15, 0)


def test_kesim():
    assert kesim.coz("1500x2, 850 X 4 mm; 300") == [(1500, 2), (850, 4), (300, 1)]
    assert kesim.plan([(1500, 4)], 6000)["boy"] == 2  # testere payı yüzünden dördüncü parça sığmaz
    assert kesim.plan([(1490, 4)], 6000) == dict(parca=4, boy=1, artan=28)
    assert kesim.boy_mm(dict(boy=None, birim="m", birim_miktar=7.65)) == 7650


@pytest.mark.parametrize("degisti", [False, True])
def test_eski_surumden_gecis(degisti):
    for x in ayar.VERI.glob("istakip.db*"):
        x.unlink()
    d = vt.baglan()
    d.executescript(vt.SEMA[0] + ";PRAGMA user_version=1;")
    d.execute("INSERT INTO urun (kod, ad, mevcut, arama) VALUES ('A','A',7,'a')")
    if degisti:
        d.execute("UPDATE asama SET ad = 'Boru' WHERE ad = 'Boya'")
    d.close()
    vt.hazirla()
    d = vt.baglan()
    assert dict(d.execute("SELECT * FROM stok").fetchone())["mevcut"] == 7
    asama = [a[0] for a in d.execute("SELECT ad FROM asama ORDER BY sira")]
    assert asama == (["Kesim", "Büküm", "Kaynak", "Boru"] if degisti else
                     ["Testere Kesim", "Lazer Kesim", "Boru Lazer", "Büküm"])
    d.close()


def test_kod_yazilip_birakilan_satir_kaybolmaz(c):
    c.urun("SP501004")
    s = _teklif(c, [dict(kod_giris="YOK1", kalem_ad="", birim_fiyat="")]).get_data(as_text=True)
    assert "YOK1 kodlu ürün bulunamadı" in s and 'value="YOK1"' in s
    assert "SP501004 Profil" in _teklif(c, [dict(kod_giris="sp501004", kalem_ad="")]).get_data(as_text=True)
    api = c.get("/api/urunler?q=p501004").json
    assert [(u["kod"], u["tam"]) for u in api] == [("SP501004", False)]
    assert c.get("/api/urunler?q=sp501004").json[0]["tam"] and len(c.get("/api/urunler?q=").json) == 1
    assert "/yazdir?oto=1" in _teklif(c, [{}], sonra="yazdir").request.url


def test_musteri_karti(c):
    _teklif(c, [{}], musteri="ÖRNEK Işık Ltd", telefon="0555")
    _teklif(c, [{}], musteri="örnek ışık ltd")
    _teklif(c, [{}], musteri="Örnek Işık Ltd Şubesi")
    s = c.get("/musteriler?q=örnek+0555").get_data(as_text=True)
    mid = int(re.search(r"/musteriler/(\d+)", s)[1])
    s = c.get(f"/musteriler/{mid}").get_data(as_text=True)
    assert "-0001" in s and "-0002" in s and "-0003" not in s
    s = c.post(f"/musteriler/{mid}", ad="Yeni Ünvan", adres="Konya", yetkili="", telefon="1").get_data(as_text=True)
    assert "Yeni Ünvan" in s and "-0002" in s
    assert "-0001" in c.get("/teklif?q=yeni+unvan").get_data(as_text=True)
    assert "zaten var" in c.post("/musteriler/yeni", ad="yeni ünvan").get_data(as_text=True)
    assert 'value="Konya"' in c.get(f"/teklif/yeni?musteri={mid}").get_data(as_text=True)
    c.post(f"/musteriler/{mid}/sil")
    assert c.get(f"/musteriler/{mid}").status_code == 404 and c.get("/teklif/1").status_code == 200


def test_excel_kendiliginden_bulunur(c, tmp_path, monkeypatch):
    monkeypatch.setattr(excel.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(ayar, "BASE", tmp_path / "yok")

    def yaz(yol, kod, sayfalar=("NewOrder", "NewProduct", "NewCustomer"), zaman=1):
        yol.parent.mkdir(parents=True, exist_ok=True)
        k = openpyxl.Workbook()
        k.active.title = "Home"
        for ad in sayfalar:
            k.create_sheet(ad)
        if "NewProduct" in sayfalar:
            for satir in (["Stok Kodu", "Ürün Açıklaması", "Birim/Adet", "Birim"], [kod, "Profil", 6, "m"]):
                k["NewProduct"].append(satir)
            k["NewProduct"].append(["P2", "Parça", 1, "kg"])
            for i, kod2 in enumerate((kod, "p2", "YOKTUR")):
                k["NewOrder"].cell(6 + i, 22, kod2)
            k["NewOrder"].cell(6, 23, "Tevkifat"); k["NewOrder"].cell(7, 23, 0)
            for satir in (["Firma Adı-Ünvanı", "Adres"], ["Örnek Ltd", "Konya"]):
                k["NewCustomer"].append(satir)
        k.save(yol)
        os.utime(yol, (zaman, zaman))
    d = vt.baglan()
    assert excel.otomatik(d) is None
    yaz(tmp_path / "Desktop" / "ESKI.xlsm", "ESKI")
    yaz(tmp_path / "OneDrive - Firma" / "Masaüstü" / "Teklif" / "YENI.xlsm", "YENI", zaman=5)
    yaz(tmp_path / "Downloads" / "baska.xlsm", "BASKA", ("Sayfa1",), zaman=9)
    (tmp_path / "Documents").mkdir()
    (tmp_path / "Documents" / "~$YENI.xlsm").write_text("kilit")
    (tmp_path / "Documents" / "bozuk.xlsm").write_text("bozuk")
    o = excel.otomatik(d)
    assert (o["yeni_urun"], o["takim"]) == (2, 1)
    assert [u[0] for u in d.execute("SELECT kod FROM urun ORDER BY id")] == ["YENI", "P2"]
    assert [tuple(t) for t in d.execute("SELECT ad, adet FROM takim t JOIN takim_kalem ON takim_id = t.id")] == \
        [("YENI Profil", 1), ("YENI Profil", 1)]
    # takımlardan önceki sürümle aktarım yapmış kurulum: yalnızca takımlar gelir
    d.execute("DELETE FROM takim")
    assert excel.otomatik(d) is None  # kullanıcı sildiyse geri gelmez
    d.execute("DELETE FROM ayar WHERE anahtar = 'takim_oto'")
    assert excel.otomatik(d) == dict(takim=1)
    d.execute("DELETE FROM takim")
    d.execute("DELETE FROM urun")
    assert excel.otomatik(d) is None  # bir kez yapılır, silinen kartlar geri gelmez
    d.close()
    s = c.get("/").get_data(as_text=True)
    assert "YENI.xlsm dosyasından 2 stok kartı, 1 müşteri kartı" in s


def test_takim(c):
    _fiyat_kur(c)
    a, b = c.urun("A1"), c.urun("B1")
    satir = dict(urun_id=[a, ""], kod_giris=["A1", "b1"], kalem_ad=["x", ""], adet=["2", "1,5"])
    assert "2 parça" in c.post("/takimlar/yeni", ad="Kepçe", **satir).get_data(as_text=True)
    assert [(k["kod"], k["adet"]) for k in c.get("/api/takim/1").json] == [("A1", 2), ("B1", 1.5)]
    assert "zaten var" in c.post("/takimlar/yeni", ad="KEPÇE", **satir).get_data(as_text=True)
    for ek, hata in [(dict(adet=["0", "1"]), "sıfırdan büyük"), (dict(kod_giris=["A1", "YOK"]), "stokta bulunamadı")]:
        assert hata in c.post("/takimlar/1", ad="Kepçe", **{**satir, **ek}).get_data(as_text=True)
    assert len(c.get("/api/takim/1").json) == 2
    c.post(f"/stok/{b}/sil")
    assert len(c.get("/api/takim/1").json) == 1
    for yol in ("/teklif/yeni", "/isler/yeni"):
        assert "Kepçe</option>" in c.get(yol).get_data(as_text=True)
    c.post("/takimlar/1/sil")
    assert c.get("/takimlar/1").status_code == 404


def test_siparis_ve_toplu_stok(c):
    _fiyat_kur(c)
    a, b = c.urun("A1", "0", "0"), c.urun("B1", "5", "0")
    satir = dict(id=[a, b], eski_mevcut=["0", "5"], eski_kritik=["0", "0"])
    assert "2 ürün" in c.post("/stok/sayim", mevcut=["10", "5"], kritik=["7", "1"], **satir).get_data(as_text=True)
    assert "eksi olamaz" in c.post("/stok/sayim", mevcut=["-1", "5"], kritik=["7", "1"], **satir).get_data(as_text=True)
    d = vt.baglan()
    oku = lambda u: tuple(d.execute("SELECT mevcut, kullanilabilir, azalan FROM stok WHERE id = ?", (u,)).fetchone())
    assert (oku(a), oku(b)) == ((10, 10, 0), (5, 5, 0))
    # sayfa açıkken stok değiştiyse dokunulmayan kutu eskiyi geri yazmaz
    c.post("/stok/sayim", id=[b], mevcut=["3"], eski_mevcut=["3"], kritik=["2"], eski_kritik=["1"])
    assert oku(b)[0] == 5
    _teklif(c, [dict(urun_id=a, kalem_ad="A", adet="4", birim_fiyat="10")])
    tid = d.execute("SELECT MAX(id) FROM teklif").fetchone()[0]
    s = c.post(f"/teklif/{tid}/siparis", asama=["Büküm"]).get_data(as_text=True)
    assert "siparişe dönüştü" in s and "Stok azaldı: A1 (6)" in s
    assert oku(a) == (10, 6, 1)
    c.post(f"/teklif/{tid}/siparis")
    assert d.execute("SELECT COUNT(*) FROM is_emri").fetchone()[0] == 1
    is_id = d.execute("SELECT id FROM is_emri").fetchone()[0]
    c.post(f"/isler/{is_id}/asama", hedef=2, konum=0)
    assert oku(a) == (6, 6, 1)
    d.close()


def test_gruplar_ve_ebat():
    from istakip.grup import ebat_bul, grup_bul
    for kod, endeks, beklenen in [("SP505", "SP505", "profil"), ("SB1023", "SB1023", "profil"), ("SB12", "SDM12", "sdm"),
                                  ("SK40", "KB1", "kosebent"), ("SL508", "LM1", "lama"), ("SU120", "NP1", "npu"),
                                  ("SAC1", "SC4", "sac"), ("110P", "SP1501505", "tarim"), ("KULAK", "KRK6", "tarim"),
                                  ("BICAK", "KBC1", "tarim"), ("LSAC", "KSM1", "hizmet"), ("SK50", "", "kosebent")]:
        assert grup_bul(kod, endeks) == beklenen, kod
    assert ebat_bul("sac", "1500x3000x2,5 mm Sac") == (1500, 3000, 2.5)
    assert ebat_bul("sac", "1200x240x4 mm Sac", 89.5) == (None, None, None)
    assert ebat_bul("npu", "NPU Demiri - 6,9 metre") == (None, 6900, None)


def test_degisken_boy_ve_sac(c):
    _fiyat_kur(c)
    c.post("/stok/yeni", kod="SK40", ad="Köşebent", birim="kg", birim_miktar="15", mevcut="10", kritik="0", endeks="SC4")
    c.post("/stok/yeni", kod="SAC1", ad="Sac", grup="sac", en="1000", boy="2000", kalinlik="2", mevcut="5", endeks="SC4")
    k, s = c.stok("SK40"), c.stok("SAC1")
    assert (k["grup"], s["birim"], s["birim_miktar"]) == ("kosebent", "kg", 31.44)
    d = vt.baglan()
    fiyat.oran_yaz(d, dict(kosebent=[10, 0, 0, 0, 0]))
    f = fiyat.Fiyatlar(d)
    assert (f.birim("SC4", 0, "kosebent"), f.birim("SC4", 0, "sac")) == (18, 20) and f.oran["profil"][0] == 20
    _teklif(c, [dict(urun_id=k["id"], adet="2", olcu="3", kesim="2900"), dict(urun_id=s["id"], adet="1", olcu="1000 x 1000")])
    t = d.execute("SELECT MAX(id) FROM teklif").fetchone()[0]
    assert [tuple(r) for r in d.execute("SELECT birim_miktar, olcu FROM teklif_kalem WHERE teklif_id = ?", (t,))] == \
        [(7.5, "3"), (15.72, "1000x1000")]
    assert "Boy 3 m" in c.get(f"/teklif/{t}/yazdir").get_data(as_text=True)
    c.post(f"/teklif/{t}/siparis")
    # 2 x 3 m = 1 standart boy, yarım sac = 0,5 adet
    assert (c.stok("SK40")["kullanilabilir"], c.stok("SAC1")["kullanilabilir"]) == (9, 4.5)
    is_id = d.execute("SELECT MAX(id) FROM is_emri").fetchone()[0]
    c.post(f"/isler/{is_id}/asama", hedef=1, konum=0)
    assert (c.stok("SK40")["mevcut"], c.stok("SAC1")["mevcut"]) == (9, 4.5)
    for satir, hata in [(dict(urun_id=k["id"], olcu="25"), "20 metre"), (dict(urun_id=s["id"], olcu="5"), "en x boy"),
                        (dict(urun_id=k["id"], olcu="3", kesim="4000"), "çıkmaz"), (dict(olcu="3"), "değiştirilemez")]:
        assert hata in _teklif(c, [satir]).get_data(as_text=True), hata
    d.close()


def test_toplu_fiyat(c):
    _fiyat_kur(c)
    bos = dict(ad="", dolar="", tl="", baz="", carpan="")
    def kodlar(*satirlar):
        return c.post("/fiyatlar/kodlar", **{a: [s.get(a, "") for s in satirlar] for a in ("eski", "kod", *bos)}).get_data(as_text=True)
    assert "2 fiyat kodu" in kodlar(dict(eski="Sac|0,5|||", kod="SC4", ad="Sac", dolar="0,75"), dict(kod="YENİ", ad="Yeni", tl="5"), bos)
    assert "geri dönüyor" in kodlar(dict(eski="x", kod="SC4", ad="Sac", baz="KPC"))
    d = vt.baglan()
    assert fiyat.Fiyatlar(d).kod_tl("SC4") == 30 and fiyat.Fiyatlar(d).kod_tl("YENİ") == 5
    r = c.post("/fiyatlar/liste", kod=["SP505015", "sdm12", ""], fiyat=["100,1", "55", ""], eski=["100,1", "", ""])
    assert "1 liste fiyatı" in r.get_data(as_text=True)
    # indir, değiştir, geri yükle
    k = openpyxl.load_workbook(BytesIO(c.get("/fiyatlar/excel").data))
    k["Liste Fiyatları"].append(["SP99", "1.234,50"])
    k["Liste Fiyatları"].append(["XX1", 5])
    next(r for r in k["Fiyat Kodları"].iter_rows() if r[0].value == "SC4")[2].value = 1
    k["Kur ve Oranlar"]["A2"] = 50
    k["Kur ve Oranlar"]["B8"] = 12
    b = BytesIO(); k.save(b); b.seek(0)
    s = c.post("/fiyatlar/excel", dosya=(b, "f.xlsx")).get_data(as_text=True)
    assert "3 liste fiyatı" in s and "XX1" in s
    f = fiyat.Fiyatlar(d)
    assert f.liste["SP99"] == 1234.5 and f.kod_tl("SC4") == 50 and f.oran["kosebent"][0] == 12 and f.oran["profil"][0] == 20
    assert f.kod_tl("KPC") == (50 + 10) * 100
    b = BytesIO(); k = openpyxl.Workbook(); k.active.append(["Stok Kodu", "Liste Fiyatı"]); k.active.append(["SP99", 7]); k.save(b); b.seek(0)
    c.post("/fiyatlar/excel", dosya=(b, "f.xlsx"))
    f = fiyat.Fiyatlar(d)
    assert f.liste["SP99"] == 7 and f.kur == 50
    d.close()


def test_stok_excel_araya_giren_hareketi_ezmez(c):
    u = c.urun("SP1", "10")
    k = openpyxl.load_workbook(BytesIO(c.get("/stok/excel").data))
    c.post(f"/stok/{u}/hareket", tur="cikis", miktar="4")
    k.active["H2"] = "SP1"
    k.active.append(["SAC9", "1000x2000x1 mm Sac", None, None, None, 3])
    b = BytesIO(); k.save(b); b.seek(0)
    c.post("/ayarlar/excel", dosya=(b, "s.xlsx"), geri="/stok")
    assert c.stok("SP1")["mevcut"] == 6 and c.stok("SP1")["endeks"] == "SP1"
    s = c.stok("SAC9")
    assert (s["grup"], s["en"], s["boy"], s["birim_miktar"], s["mevcut"]) == ("sac", 1000, 2000, 15.72, 3)
