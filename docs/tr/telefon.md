# Android ile açılış ve kapanış

[Genel bakış](../../README.tr.md) · [Kurulum](kurulum.md) · [İşletim](isletim.md) · [Deneyimler](deneyimler.md) · [English](../android.md)

Telefonda Tailscale bağlı, Hermes Agent özel HTTPS adresiyle eşleşmiş ve MacroDroid etkin olmalı. Önce açık makinede Hermes’e bağlanmayı doğrula. Uygulamanın kayıtlı Direct adresini değiştirme.

## İki makro

MacroDroid → Add Macro → Triggers → Applications → **Application Launched/Closed** yolunu kullan. İki makroda da listeden yalnızca **Hermes Agent** seç.

| Makro | Tetikleyici | X-Hermes-Event |
|---|---|---|
| Hermes Uyandır | Application Launched | `open` veya başlığı kaldır |
| Hermes Kapat | Application Closed | `close` |

Her makroda Actions → HTTP Request seç. Yöntem **POST**, gövde boş, zaman aşımı 30 saniye. URL aşağıdaki kalıptadır. Yer tutucuyu kendi Cloud Run relay hizmetinin ana adresiyle değiştir.

```text
https://<relay-host>/wake
```

Header Parameters altında her iki makroya da `X-Hermes-Key` ekle. Değer, Secret Manager’daki 64 karakterlik mobil anahtarın kendisi. Başına Bearer koyma. Kapanış makrosuna ikinci başlık olarak `X-Hermes-Event` ekle ve değerini küçük harfle `close` yap. Eksik olay başlığı açılış sayılır. Telefonda bekleme eylemi ekleme. Anahtarı URL’ye koyma, ekran görüntüsü veya makro yedeğiyle paylaşma.

**Menü tuzağı.** App Enabled/Disabled sistemde uygulamanın etkinlik ayarını izler. App Activity Launched/Closed bir Android aktivite adı ister. Enter Activity Name görürsen geri dön. Doğru seçenekte uygulama listesi gelir. Eski tetikleyicileri kaldır. İstenirse kullanım erişimini ver. Makro arka planda duruyorsa otomatik başlatmayı ve pil kısıtlamalarını kontrol et.

## Gerçek telefon testi

1. Google Cloud’da VM durumunu TERMINATED, Telegram’da Kilitsiz olarak doğrula. Tailscale bağlı kalsın.
2. Yalnızca Hermes’e dokun. Telegram güç komutu veya Test Actions kullanma. Relay günlüğünde ilk POST ve Compute Engine’de start işlemi görünmeli.
3. Bağlantı kurulunca kısa bir mesaj gönder. İlk açılışta bağlantı yaklaşık 80 saniye sürebiliyor. Sending takılı kalırsa önce oturum geçmişini kontrol et. Çift görev oluşturmamak için körlemesine tekrar gönderme.
4. Yanıt gelince ana ekrana dön. İkinci POST, ardından system/state içinde close_at görünmeli. Hermes’i yeniden açmadan stop ve TERMINATED kayıtlarını bekle.
5. Ayrı bir denemede 60 saniye içinde geri dön. close_at silinmeli. Sonra tekrar çıkıp makinenin durduğunu doğrula.

Manuel Test Actions yalnız HTTP eylemini sınar. Tetikleyicinin gerçekten çalıştığını görmek için makronun son çalışma zamanını ve bulut kayıtlarını birlikte kontrol et.
