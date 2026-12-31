"""SQLite şeması ve yardımcılar."""
import re
import sqlite3
import unicodedata
from contextlib import contextmanager
from datetime import date, datetime

from . import ayar, grup

DB = ayar.VERI / "istakip.db"
YEDEK = ayar.VERI / "yedek"

# Her eleman bir şema sürümü. Yayınlanmış bir elemanı DEĞİŞTİRMEYİN; yenisini ekleyin.
# Güncelleme geri alınabildiği için değişiklikler eski kodla da çalışacak şekilde ekleyici olmalı.
SEMA = ["""
CREATE TABLE ayar (anahtar TEXT PRIMARY KEY, deger TEXT NOT NULL);
CREATE TABLE urun (
  id INTEGER PRIMARY KEY, kod TEXT NOT NULL UNIQUE, ad TEXT NOT NULL,
  birim TEXT NOT NULL DEFAULT 'ad', birim_miktar REAL NOT NULL DEFAULT 1,
  mevcut REAL NOT NULL DEFAULT 0, kritik REAL NOT NULL DEFAULT 0,
  raf TEXT NOT NULL DEFAULT '', arama TEXT NOT NULL, aktif INTEGER NOT NULL DEFAULT 1);
CREATE TABLE musteri (
  id INTEGER PRIMARY KEY, ad TEXT NOT NULL, adres TEXT NOT NULL DEFAULT '',
  yetkili TEXT NOT NULL DEFAULT '', telefon TEXT NOT NULL DEFAULT '', arama TEXT NOT NULL,
  anahtar TEXT NOT NULL UNIQUE);
CREATE TABLE personel (id INTEGER PRIMARY KEY, ad TEXT NOT NULL UNIQUE);
CREATE TABLE asama (id INTEGER PRIMARY KEY, ad TEXT NOT NULL UNIQUE, sira INTEGER NOT NULL);
CREATE TABLE is_emri (
  id INTEGER PRIMARY KEY, no TEXT NOT NULL UNIQUE, musteri TEXT NOT NULL,
  yetkili TEXT NOT NULL DEFAULT '', telefon TEXT NOT NULL DEFAULT '',
  sorumlu TEXT NOT NULL DEFAULT '', termin TEXT NOT NULL DEFAULT '',
  acil INTEGER NOT NULL DEFAULT 0, notlar TEXT NOT NULL DEFAULT '',
  durum TEXT NOT NULL DEFAULT 'bekliyor'
    CHECK (durum IN ('bekliyor','uretimde','hazir','teslim','iptal')),
  konum INTEGER NOT NULL DEFAULT 0, stok_dusuldu INTEGER NOT NULL DEFAULT 0,
  olusturma TEXT NOT NULL, hazir_tarih TEXT, teslim_tarih TEXT, arama TEXT NOT NULL);
CREATE INDEX ix_is_durum ON is_emri(durum);
CREATE TABLE is_kalem (
  id INTEGER PRIMARY KEY, is_id INTEGER NOT NULL REFERENCES is_emri(id) ON DELETE CASCADE,
  urun_id INTEGER REFERENCES urun(id), kod TEXT NOT NULL DEFAULT '', ad TEXT NOT NULL,
  adet REAL NOT NULL, birim TEXT NOT NULL DEFAULT 'ad', birim_miktar REAL NOT NULL DEFAULT 1,
  aciklama TEXT NOT NULL DEFAULT '');
CREATE INDEX ix_kalem_is ON is_kalem(is_id);
CREATE INDEX ix_kalem_urun ON is_kalem(urun_id);
CREATE TABLE is_asama (
  id INTEGER PRIMARY KEY, is_id INTEGER NOT NULL REFERENCES is_emri(id) ON DELETE CASCADE,
  ad TEXT NOT NULL, sira INTEGER NOT NULL, basladi TEXT, bitti TEXT, UNIQUE(is_id, sira));
CREATE TABLE is_gecmis (
  id INTEGER PRIMARY KEY, is_id INTEGER NOT NULL REFERENCES is_emri(id) ON DELETE CASCADE,
  zaman TEXT NOT NULL, metin TEXT NOT NULL);
CREATE INDEX ix_gecmis_is ON is_gecmis(is_id);
CREATE TABLE stok_hareket (
  id INTEGER PRIMARY KEY, urun_id INTEGER NOT NULL REFERENCES urun(id), zaman TEXT NOT NULL,
  tur TEXT NOT NULL, miktar REAL NOT NULL, sonrasi REAL NOT NULL,
  aciklama TEXT NOT NULL DEFAULT '', is_id INTEGER REFERENCES is_emri(id) ON DELETE SET NULL);
CREATE INDEX ix_hareket_urun ON stok_hareket(urun_id);
CREATE VIEW stok AS
  SELECT t.*, (t.kullanilabilir < 0 OR (t.kritik > 0 AND t.kullanilabilir <= t.kritik)) AS azalan
  FROM (SELECT u.*, COALESCE(a.m, 0) AS ayrilan, u.mevcut - COALESCE(a.m, 0) AS kullanilabilir
        FROM urun u LEFT JOIN (
          SELECT k.urun_id, SUM(k.adet) AS m FROM is_kalem k JOIN is_emri i ON i.id = k.is_id
          WHERE i.durum IN ('bekliyor','uretimde') GROUP BY k.urun_id) a ON a.urun_id = u.id
        WHERE u.aktif = 1) t;
INSERT INTO asama (ad, sira) VALUES ('Kesim',1),('Büküm',2),('Kaynak',3),('Boya',4);
""", """
-- 1.1: teklif, fiyat tabloları, kesim ölçüleri, tedarik
ALTER TABLE urun ADD COLUMN endeks TEXT NOT NULL DEFAULT '';
ALTER TABLE urun ADD COLUMN boy INTEGER;
ALTER TABLE is_kalem ADD COLUMN kesim TEXT NOT NULL DEFAULT '';
CREATE TABLE fiyat_kod (
  kod TEXT PRIMARY KEY, ad TEXT NOT NULL, baz TEXT, carpan REAL NOT NULL DEFAULT 1,
  dolar REAL NOT NULL DEFAULT 0, tl REAL NOT NULL DEFAULT 0, sira INTEGER NOT NULL DEFAULT 0);
CREATE TABLE liste_fiyat (kod TEXT PRIMARY KEY, fiyat REAL NOT NULL);
CREATE TABLE teklif (
  id INTEGER PRIMARY KEY, no TEXT NOT NULL UNIQUE, musteri TEXT NOT NULL, adres TEXT NOT NULL DEFAULT '',
  yetkili TEXT NOT NULL DEFAULT '', telefon TEXT NOT NULL DEFAULT '', hazirlayan TEXT NOT NULL DEFAULT '',
  tarih TEXT NOT NULL, opsiyon TEXT NOT NULL, odeme INTEGER NOT NULL DEFAULT 0 CHECK (odeme BETWEEN 0 AND 4),
  tevkifat INTEGER NOT NULL DEFAULT 0 CHECK (tevkifat IN (0, 50)), iskonto REAL NOT NULL DEFAULT 0,
  notlar TEXT NOT NULL DEFAULT '', kur REAL NOT NULL DEFAULT 0, genel REAL NOT NULL DEFAULT 0,
  durum TEXT NOT NULL DEFAULT 'acik' CHECK (durum IN ('acik','onay','red')),
  is_id INTEGER REFERENCES is_emri(id) ON DELETE SET NULL, arama TEXT NOT NULL);
CREATE TABLE teklif_kalem (
  id INTEGER PRIMARY KEY, teklif_id INTEGER NOT NULL REFERENCES teklif(id) ON DELETE CASCADE,
  urun_id INTEGER REFERENCES urun(id), kod TEXT NOT NULL DEFAULT '', ad TEXT NOT NULL, adet REAL NOT NULL,
  birim TEXT NOT NULL DEFAULT 'ad', birim_miktar REAL NOT NULL DEFAULT 1, birim_fiyat REAL NOT NULL,
  elle INTEGER NOT NULL DEFAULT 0, tevkifatli INTEGER NOT NULL DEFAULT 1,
  aciklama TEXT NOT NULL DEFAULT '', kesim TEXT NOT NULL DEFAULT '');
CREATE INDEX ix_tkalem ON teklif_kalem(teklif_id);
CREATE TABLE tedarik (
  id INTEGER PRIMARY KEY, urun_id INTEGER NOT NULL REFERENCES urun(id), miktar REAL NOT NULL,
  tedarikci TEXT NOT NULL DEFAULT '', beklenen TEXT NOT NULL DEFAULT '', olusturma TEXT NOT NULL, geldi TEXT);
DROP VIEW stok;
CREATE VIEW stok AS
  SELECT t.*, (t.kullanilabilir < 0 OR (t.kritik > 0 AND t.kullanilabilir <= t.kritik)) AS azalan
  FROM (SELECT u.*, COALESCE(a.m, 0) AS ayrilan, u.mevcut - COALESCE(a.m, 0) AS kullanilabilir,
          (SELECT COALESCE(SUM(miktar), 0) FROM tedarik WHERE urun_id = u.id AND geldi IS NULL) AS yolda
        FROM urun u LEFT JOIN (
          SELECT k.urun_id, SUM(k.adet) AS m FROM is_kalem k JOIN is_emri i ON i.id = k.is_id
          WHERE i.durum IN ('bekliyor','uretimde') GROUP BY k.urun_id) a ON a.urun_id = u.id
        WHERE u.aktif = 1) t;
-- Hazır gelen aşamalar değiştirilmediyse işletmeye uygun olanlarla değiştir
CREATE TEMP TABLE _varsayilan AS SELECT (SELECT GROUP_CONCAT(ad) FROM (SELECT ad FROM asama ORDER BY sira))
  = 'Kesim,Büküm,Kaynak,Boya' AS evet;
DELETE FROM asama WHERE (SELECT evet FROM _varsayilan);
INSERT INTO asama (ad, sira) SELECT ad, sira FROM (SELECT 'Testere Kesim' ad, 1 sira UNION ALL
  SELECT 'Lazer Kesim', 2 UNION ALL SELECT 'Boru Lazer', 3 UNION ALL SELECT 'Büküm', 4)
  WHERE (SELECT evet FROM _varsayilan);
DROP TABLE _varsayilan;
""", """
CREATE TABLE takim (id INTEGER PRIMARY KEY, ad TEXT NOT NULL, arama TEXT NOT NULL UNIQUE);
CREATE TABLE takim_kalem (
  id INTEGER PRIMARY KEY, takim_id INTEGER NOT NULL REFERENCES takim(id) ON DELETE CASCADE,
  urun_id INTEGER NOT NULL REFERENCES urun(id), adet REAL NOT NULL DEFAULT 1);
CREATE INDEX ix_takim_kalem ON takim_kalem(takim_id);
""", """
-- 1.5: stok grupları, sac ölçüsü, satırda değişken boy (stok_adet: stoktaki standart boy karşılığı)
ALTER TABLE urun ADD COLUMN grup TEXT NOT NULL DEFAULT '';
ALTER TABLE urun ADD COLUMN en REAL;
ALTER TABLE urun ADD COLUMN kalinlik REAL;
UPDATE urun SET grup = grup_bul(kod, endeks);
UPDATE urun SET en = ebat(grup, ad, birim_miktar, 0), kalinlik = ebat(grup, ad, birim_miktar, 2) WHERE grup = 'sac';
UPDATE urun SET boy = ebat(grup, ad, birim_miktar, 1) WHERE boy IS NULL;
ALTER TABLE teklif_kalem ADD COLUMN olcu TEXT NOT NULL DEFAULT '';
ALTER TABLE is_kalem ADD COLUMN olcu TEXT NOT NULL DEFAULT '';
ALTER TABLE is_kalem ADD COLUMN stok_adet REAL;
DROP VIEW stok;
CREATE VIEW stok AS
  SELECT t.*, (t.kullanilabilir < 0 OR (t.kritik > 0 AND t.kullanilabilir <= t.kritik)) AS azalan
  FROM (SELECT u.*, COALESCE(a.m, 0) AS ayrilan, ROUND(u.mevcut - COALESCE(a.m, 0), 4) AS kullanilabilir,
          (SELECT COALESCE(SUM(miktar), 0) FROM tedarik WHERE urun_id = u.id AND geldi IS NULL) AS yolda
        FROM urun u LEFT JOIN (
          SELECT k.urun_id, SUM(COALESCE(k.stok_adet, k.adet)) AS m FROM is_kalem k JOIN is_emri i ON i.id = k.is_id
          WHERE i.durum IN ('bekliyor','uretimde') GROUP BY k.urun_id) a ON a.urun_id = u.id
        WHERE u.aktif = 1) t;
"""]


def baglan():
    db = sqlite3.connect(DB, timeout=15, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


@contextmanager
def islem(db):
    """Yazma işlemi: ya hepsi kaydedilir ya hiçbiri."""
    db.execute("BEGIN IMMEDIATE")
    try:
        yield db
    except BaseException:
        db.execute("ROLLBACK")
        raise
    db.execute("COMMIT")


def hazirla():
    ayar.VERI.mkdir(parents=True, exist_ok=True)
    db = baglan()
    try:
        db.execute("PRAGMA journal_mode=WAL")
        db.create_function("grup_bul", 2, grup.grup_bul)
        db.create_function("ebat", 4, lambda g, ad, kilo, i: grup.ebat_bul(g, ad, kilo)[i])
        v = db.execute("PRAGMA user_version").fetchone()[0]
        for i in range(v, len(SEMA)):
            db.executescript(f"BEGIN;{SEMA[i]};PRAGMA user_version={i + 1};COMMIT;")
    finally:
        db.close()


def yedekle(ad=None):
    """Tutarlı bir kopya alır; günlük yedeklerin son 30'unu saklar."""
    YEDEK.mkdir(parents=True, exist_ok=True)
    hedef = YEDEK / (ad or f"gunluk-{date.today().isoformat()}.db")
    gecici = hedef.with_suffix(".tmp")
    gecici.unlink(missing_ok=True)
    k, h = sqlite3.connect(DB), sqlite3.connect(gecici)
    try:
        k.backup(h)
        # WAL kipini kapat ki yedek tek dosya olarak taşınabilsin
        h.execute("PRAGMA journal_mode=DELETE")
    finally:
        h.close()
        k.close()
    gecici.replace(hedef)
    for desen, adet in (("gunluk-*.db", 30), ("elle-*.db", 5)):
        for eski in sorted(YEDEK.glob(desen))[:-adet]:
            eski.unlink(missing_ok=True)
    return hedef


def simdi():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def sade(metin):
    """Türkçe harf ve büyük/küçük farkını yok sayan arama metni."""
    m = str(metin or "").replace("ı", "i").replace("İ", "i").lower()
    m = "".join(c for c in unicodedata.normalize("NFKD", m) if not unicodedata.combining(c))
    return " ".join(m.split())


def kod_duzelt(kod):
    if isinstance(kod, float) and kod.is_integer():
        kod = int(kod)
    return " ".join(str(kod or "").replace("i", "İ").replace("ı", "I").upper().split())


class Hata(ValueError):
    """Kullanıcıya gösterilecek hata."""


def sayi(metin, ad="Sayı", bos=None):
    """'1,5' '1.5' ve '1.250' (binlik) yazımlarını kabul eder."""
    if isinstance(metin, bool):
        raise Hata(f"{ad} geçerli değil.")
    if isinstance(metin, (int, float)):
        d = float(metin)
    else:
        m = str(metin or "").strip().replace(" ", "")
        if not m:
            if bos is None:
                raise Hata(f"{ad} boş bırakılamaz.")
            return bos
        if "," in m:
            m = m.replace(".", "").replace(",", ".")
        elif re.fullmatch(r"[+-]?[1-9]\d{0,2}(\.\d{3})+", m):
            m = m.replace(".", "")
        if not re.fullmatch(r"[+-]?(\d+\.?\d*|\.\d+)", m):
            raise Hata(f"{ad} geçerli bir sayı değil.")
        d = float(m)
    if not abs(d) < 1e9:  # NaN ve sonsuzu da eler
        raise Hata(f"{ad} çok büyük.")
    return round(d, 4)


def bicim(d):
    """1234.5 -> 1234,5 (form alanlarına geri yazılabilir)"""
    if d is None:
        return ""
    m = f"{float(d):.3f}".rstrip("0").rstrip(".")
    return "0" if m == "-0" else m.replace(".", ",")
