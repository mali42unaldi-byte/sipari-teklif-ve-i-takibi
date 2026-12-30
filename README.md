# İş Takip

Stok ve iş emri takibi. Windows 10/11 (64 bit) bilgisayarda çalışır, tarayıcıdan kullanılır; telefon ve masaüstüne uyumludur.

- **Stok:** giriş, çıkış, sayım, raf ve hareket geçmişi
- **Azalan stok uyarısı:** kritik seviyeye inen ürünler ekranda ve bildirim olarak çıkar
- **İş emirleri:** liste, aşama panosu, atölye için tam ekran görünüm, yazdırılabilir form
- **Aşamalar:** Bekliyor → sizin aşamalarınız → Hazır → Teslim edildi
- **Excel'den aktarma:** ürünler, müşteriler, çalışanlar
- **GitHub'dan otomatik güncelleme**, günlük yedek

## Kurulum

1. Bu sayfada **Code → Download ZIP** deyin.
2. İnen ZIP'e sağ tıklayıp **Tümünü ayıkla** deyin.
3. Açılan klasörde **KUR.bat** dosyasına çift tıklayın. "Windows kişisel bilgisayarınızı korudu" uyarısı çıkarsa *Ek bilgi → Yine de çalıştır* deyin.
4. Port numarasını ve telefondan erişim isteyip istemediğinizi seçin.

Python'u ayrıca kurmanız gerekmez, kurulum kendisi indirir. İnternet bağlantısı gerekir. Program `%LOCALAPPDATA%\IsTakip` klasörüne kurulur; masaüstünde **Is Takip** kısayolu oluşur.

İlk açılışta **Ayarlar → Excel'den aktar** bölümünden Excel dosyanızı seçin. Excel'de stok miktarı bulunmadığı için ardından stok listesini indirip *Mevcut Stok* ve *Kritik Seviye* sütunlarını doldurun ve aynı yerden geri yükleyin.

## Kurulum klasöründeki dosyalar

| Dosya | İşi |
|---|---|
| `BASLAT.bat` | Programı açar |
| `DURDUR.bat` | Programı kapatır |
| `AYARLAR.bat` | Port, telefon erişimi, şifre (unutulursa da buradan) |
| `GUNCELLE.bat` | Yeni sürümü hemen kurar |
| `KALDIR.bat` | Programı kaldırır, kayıtlarınızı `veri` klasöründe bırakır |

## Stok nasıl düşer?

İş emri açılınca ürünler o iş için **ayrılır** ve kullanılabilir stok azalır. İş **Hazır** olunca depodan düşülür. Aşama geri alınırsa veya iş iptal edilirse stok geri gelir. Azalan stok uyarısı kullanılabilir miktara bakar.

## Yeni sürüm yayınlama

Deponun varsayılan dalında `VERSION` dosyasındaki numarayı artırın (örneğin `1.0.1`). Kurulu programlar yeni numarayı görünce o daldaki dosyaları indirir. Yeni sürüm açılmazsa eskisine kendiliğinden dönülür. Depo herkese açık kalmalıdır; özel depodan güncelleme alınamaz.

**Depoya müşteri listesi, Excel dosyası veya `veri` klasörü yüklemeyin.** `.gitignore` bunları engeller.

## Geliştirme

```
pip install -r requirements.txt pytest
python baslatici.py --ac
pytest tests
```
