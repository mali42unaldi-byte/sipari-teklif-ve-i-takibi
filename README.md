# İş Takip

Sac, profil, boru satışı ve kesim-büküm işleri için teklif, stok ve iş emri takibi. Windows 10/11 (64 bit) bilgisayarda çalışır, tarayıcıdan kullanılır; telefon ve masaüstüne uyumludur.

- **Teklif:** peşin / 30 / 60 / 90 / 120 gün fiyatı, tevkifat, iskonto, PDF ve fatura Excel'i; tek tıkla siparişe dönüşür, stoktan düşer
- **Fiyatlar:** dolar kuru, vade ve iskonto oranları, sac/lama/köşebent endeksleri, profil ve boru listesi
- **Kesim ölçüleri:** `1500x2, 850x4` yazılır; kaç boy gerektiği hesaplanır
- **Eksikler:** siparişi alınmış ama stokta olmayan ürünler ve tedarikçiden beklenenler
- **Stok grupları:** profil, SDM boru, köşebent, lama, NPU, sac ve makine parçaları; satırda değişken boy ve sac ölçüsü
- **Toplu giriş:** stok ve fiyatlar Excel ile indirilip geri yüklenir, tablolara Excel'den yapıştırılır
- **Takımlar:** birlikte satılan parçalar tek seçimle teklife veya iş emrine eklenir
- **Müşteri kartları:** adres, yetkili, telefon; müşterinin bütün teklifleri ve iş emirleri
- **Stok:** giriş, çıkış, sayım, raf ve hareket geçmişi
- **Azalan stok uyarısı:** kritik seviyeye inen ürünler ekranda ve bildirim olarak çıkar
- **İş emirleri:** liste, aşama panosu, atölye için tam ekran görünüm, yazdırılabilir form
- **Aşamalar:** Bekliyor → sizin aşamalarınız → Hazır → Teslim edildi
- **Excel'den aktarma:** ürünler, fiyatlar, müşteriler, çalışanlar
- **GitHub'dan otomatik güncelleme**, günlük yedek

## Kurulum

1. Bu sayfada **Code → Download ZIP** deyin.
2. İnen ZIP'e sağ tıklayıp **Tümünü ayıkla** deyin.
3. Açılan klasörde **KUR.bat** dosyasına çift tıklayın. "Windows kişisel bilgisayarınızı korudu" uyarısı çıkarsa *Ek bilgi → Yine de çalıştır* deyin.
4. Port numarasını ve telefondan erişim isteyip istemediğinizi seçin.

Python'u ayrıca kurmanız gerekmez, kurulum kendisi indirir. İnternet bağlantısı gerekir. Program `%LOCALAPPDATA%\IsTakip` klasörüne kurulur; masaüstünde **Is Takip** kısayolu oluşur.

Teklif Excel'iniz (`.xlsm`) masaüstünde, İndirilenler'de veya Belgeler'de ise program ilk açılışta onu kendisi bulur; stok kartlarını, müşteri kartlarını, fiyatları ve hazır takımları açar. Birden fazla varsa en son değiştirileni kullanır ve bunu yalnızca bir kez yapar. Bulamazsa **Özet** sayfasından dosyayı seçin. Excel'de stok miktarı bulunmadığı için ardından stok listesini indirip *Mevcut Stok* ve *Kritik Seviye* sütunlarını doldurun ve aynı yerden geri yükleyin.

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

## Fiyat nasıl hesaplanır?

- **Sac, lama, köşebent, NPU ve işçilikli parçalar:** `baz kod × çarpan + dolar fiyatı × kur + TL eki`. Her vade bir önceki vadenin fiyatına yüzde ekler.
- **Profil ve borular (SP, SB, SDM):** TL liste fiyatından, seçilen vadenin iskontosu düşülür.
- Birim fiyat kuruşa yukarı yuvarlanır. Kayıtlı teklifin fiyatı, kur değişse de siz güncellemeden değişmez.

## Yeni sürüm yayınlama

Deponun varsayılan dalında `VERSION` dosyasındaki numarayı artırın (örneğin `1.0.1`). Kurulu programlar yeni numarayı görünce o daldaki dosyaları indirir. Yeni sürüm açılmazsa eskisine kendiliğinden dönülür. Depo herkese açık kalmalıdır; özel depodan güncelleme alınamaz.

**Depoya müşteri listesi, Excel dosyası veya `veri` klasörü yüklemeyin.** `.gitignore` bunları engeller.

## Geliştirme

```
pip install -r requirements.txt pytest
python baslatici.py --ac
pytest tests
```
