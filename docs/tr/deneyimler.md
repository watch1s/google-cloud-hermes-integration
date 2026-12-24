# Hermes’i telefondan uyandırma notları

[Genel bakış](../../README.tr.md) · [Kurulum](kurulum.md) · [Telefon](telefon.md) · [İşletim](isletim.md) · [English](../field-notes.md)

## 1 · Kredi bütçesi ve makine seçimi

Aylık 10 dolarlık kredi araştırma, proje geliştirme ve kişisel asistanlık için ayrıldı. 1 GB seçeneğinde araçlar için az bellek kaldığından 4 GB makineyi gerektikçe çalıştırma yaklaşımı seçildi. Model çıkarımı uzaktaki sağlayıcıda kalıyor; VM yalnızca Hermes’i, proje araçlarını ve bağlantıları çalıştırıyor. Bunun bedeli ilk bağlantıda beklemek.

## 2 · Telegram’dan gelen ilk dersler

İlk bağlantıda iki farklı uyarı ortaya çıktı. Home channel eksikliği, zamanlanmış çıktıların nereye gönderileceğiyle ilgiliydi. chatgpt.com:443 bağlantı hatası ise ağ ve ad çözümlemesini incelemeyi gerektirdi. Gateway’in metadata adresine erişimini engellerken DNS çözümleyicisini de kesmemek için systemd-resolved yerel stub dosyası bağlandı.

Bir gece kapanışın tamamlanmadığı düşünülüp VM elle durdurulmak zorunda kalınca kontrol üç aşamaya ayrıldı: isteğin alınması, STOPPING ve Google’ın doğruladığı TERMINATED. Artık kapanış bildirimi yalnızca son aşamada gönderiliyor ve kullanım sayacında durdurma isteği sonrasına körlemesine süre eklenmiyor.

## 3 · Mobil bağlantı neden tek başına yetmedi?

Tailscale ile özel HTTPS bağlantısı açık makinede sorunsuz çalıştı, ancak kapalı makinede uygulama Sending durumunda kaldı. VM üzerindeki uç nokta kendi açılış isteğini alamıyordu. Bu yüzden telefon, Cloud Run’a ayrı bir güç sinyali gönderecek şekilde ayarlandı; sohbet içeriği bu sinyale eklenmiyor.

İlk tasarım 6 dakika boşta kalınca kapanıyordu. Bir testte erken kapanışın elle gönderilen uyku komutundan kaynaklandığı ortaya çıktı; ardından çıkıştan bir dakika sonra kapanma düzenine geçildi. Üçüncü bir makro ile düzenli present sinyali göndermek de denendi, ancak son sürüm iki makroyla çalışıyor ve eski present isteklerini yok sayıyor. Çıkış kaybolursa son open üzerinden 30 dakika sayılıyor; bu nedenle yalnızca uzun süre ekrana bakmak süreyi uzatmıyor.

## 4 · Yanlış tetikleyici nasıl ayırt edildi?

İlk telefon testinde bir açılış isteği geldi ve mesaj yanıtlandı, fakat ana ekrana dönüşte ikinci istek ulaşmadı ve Hermes Kapat üzerinde Never run yazıyordu. HTTP anahtarını değiştirmeden önce tetikleyici kontrol edilince App Enabled/Disabled seçildiği fark edildi. Açılışın bir kez gerçekleşmesi doğru ayarı kanıtlamıyordu. Application Launched/Closed seçildikten sonra tüm deneme gerçekten kapalı bir VM ile tekrarlandı.

## 5 · Son uçtan uca test

Tek bir Android denemesinde Cloud Run ve Compute Engine kayıtları karşılaştırıldı. VM başlangıçta kapalı ve kilitsizdi; telefonda yanıt görüldükten sonra ana ekrana dönüldü.

| Aşama | Geçen süre |
|---|---:|
| Açılış isteğinden VM’nin çalışmasına | Yaklaşık 12 saniye |
| Ana ekrana dönüş sinyalinden durdurma isteğine | Yaklaşık 60 saniye |
| Durdurma isteğinden tam kapanışa | Yaklaşık 47 saniye |

**Kanıt sınırı.** Uygulamaya dönünce sayacın iptal edildiği ayrıca gerçek hizmete istek gönderilerek doğrulandı. 30 dakikalık sınır yerel testlerde kontrol edildi ve canlı sayaç değeri gözlemlendi; tam 30 dakika beklenerek bağımsız bir kapanış testi tamamlanmadı. Uzun araştırma görevleri ve aylık gerçek fatura bu telefon testinin kapsamı dışındaydı.
