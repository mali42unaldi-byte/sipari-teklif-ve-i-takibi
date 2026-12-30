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
from istakip import ayar, db as vt, excel, isler, web  # noqa: E402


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
                                               adet=[adet], aciklama=[""], asama=["Kesim", "Kaynak"]), **ek})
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
                "/stok/yeni", f"/stok/{u}", f"/stok/{u}/duzenle", "/ayarlar", "/stok/excel", "/ayarlar/yedek",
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
           aciklama=["", ""], asama=["Boya"])
    assert c.stok()["ayrilan"] == 2
    sayfa = c.get(f"/isler/{i}").get_data(as_text=True)
    assert "Serbest ürün" in sayfa and "Boya" in sayfa and "Kaynak" not in sayfa
    r = c.post("/isler/yeni", musteri="Kayıp Olmasın", urun_id=[u], kalem_ad=["x"], adet=["abc"], aciklama=[""])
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
