# İşletim ve sorun giderme

[Genel bakış](../../README.tr.md) · [Kurulum](kurulum.md) · [Telefon](telefon.md) · [Deneyimler](deneyimler.md) · [English](../operations.md)

## Telegram komutları

| Komut | Türkçe karşılık | İşlev |
|---|---|---|
| `/status` / `/panel` | `/durum` | VM durumunu, kilidi, kalan oturum süresini, tahmini aylık süreyi, bekleyen teslimat sayısını ve tek tıkla yönetim butonlarını (`+30 Dk`, `+1 Saat`, `Hemen Kapat`, `Kilitle`, `Yenile`) gösterir. VM’yi uyandırmaz. |
| `/sleep` | `/uyut` | Güvenli kapanış ister. Sonraki mesaj veya mobil açılış tekrar uyandırabilir. |
| `/lock` | `/kilitle` | Kapanış ister, yeni otomatik açılışları engeller. Google Cloud üzerinden yetkili elle başlatmayı engellemez. |
| `/wake` | `/uyandir` | Kilidi kaldırır ve başlatma ister. |
| `/stay` | `/tut` | VM'yi 4 saat boyunca uyanık tutar (boşta/çıkış kapanmasını durdurur; `/sleep`, `/lock`, aylık sınır ve ölü-işçi sigortası önceliklidir). |
| `/sethome` | — | Hermes tarafında zamanlanmış çıktıların varsayılan sohbetini seçer. |

Bekleyen teslimat varsa uyku ve kilit isteği reddedilir; süresi dolan Firestore kayıtları yüzünden sayaç gerçekte boş kuyrukta takılı kalmışsa otomatik sıfırlanır. İşçi yaklaşık 6 saniyede bir durum bildirir. Son sinyal 100 saniyeden eskiyse kısa kesintilerde kapanış ertelenir; ancak açılıştan veya son sinyalden itibaren 10 dakika (`STALE_FORCE_STOP = 600`, [cloud/policy.py](../../cloud/policy.py)) boyunca hiç kalp atışı gelmezse çöken işçi yüzünden VM'nin sonsuza kadar açık kalmaması için kapanışa izin verilir. Etkin işlerin korunması `gateway_state.json` bilgisinin güncel olmasına bağlıdır. İşletim sistemi veya VM düzeyindeki zorunlu kesintiler bu korumayı aşabilir.

## Maliyet ve veri

Tahmini 150 saatlik sayaç UTC ayına göre yenilenir; 15 dakikalık çıkış sayacı (`CLOSE_DELAY`) + 10. dakikada butonlu Telegram uyarısı (`WARN_BEFORE = 5 dk`), 2 saatlik mobil taban (`MOBILE_LIMIT`) + 30 dakikalık aktif kayan pencere (`ACTIVE_EXTEND`), 4 saatlik `/stay` (`STAY_LIMIT`, butonlarla en fazla `MAX_EXTEND = 6 saat`) ve 6 dakikalık Telegram boşta kalma süresi (`IDLE`) bu aylık kotayı korumak için ayarlanmıştır ve gerektiğinde [cloud/policy.py](../../cloud/policy.py) üzerinden değiştirilebilir. Araç RUNNING gözlemlerini toplar. Bu, sağlayıcının fatura ölçümü değildir. VM durduğunda disk, ağ, imaj saklama ve yardımcı hizmetlerin maliyetlerini ayrıca izle. Bütçe uyarısı otomatik kesinti sağlamaz. Uzun işler için VM’nin kendi `maxRunDuration` süre sınırını (ör. 6 saat) kontrol et.

Telegram güncellemeleri teslim edilene kadar Firestore’da içerik barındırabilir. Teslim onaylandığında mesaj içeriği kaldırılır. VM’deki SQLite kaydı yinelenen teslimatları azaltır. Gateway kabulü nihai model yanıtı değildir. Mobil anahtarı yenilerken telefonlar ve relay özeti birlikte güncellenmeli.

## Hızlı kontrol

```bash
gcloud compute instances describe hermes-agent --project="$PROJECT" --zone=us-central1-a \
  --format='value(status,lastStartTimestamp,lastStopTimestamp)'
gcloud scheduler jobs describe hermes-tick --project="$PROJECT" --location=us-central1 \
  --format='yaml(state,lastAttemptTime,status)'
gcloud logging read 'resource.type="cloud_run_revision" AND resource.labels.service_name="hermes-relay" AND httpRequest.requestUrl:"/wake"' \
  --project="$PROJECT" --freshness=10m --limit=10 --format='value(timestamp,httpRequest.status)'
gcloud compute ssh hermes-agent --project="$PROJECT" --zone=us-central1-a --tunnel-through-iap \
  --command='systemctl is-active hermes-cloud-delivery hermes-cloud-gateway'
```

SSH kontrolü VM açıkken çalışır. İlk üç kontrol makineyi uyandırmaz.

| Belirti | İlk kontrol |
|---|---|
| Never run ve relay kaydı yok | Tetikleyici, seçilen uygulama, kullanım erişimi ve pil yönetimi |
| 403 / 405 | X-Hermes-Key değeri ve POST yöntemi |
| 423 / 429 | Kilit veya aylık sınır |
| 409 / 503 | Güç geçişi, Cloud Run izinleri ve Compute Engine bağlantısı |
| 202 veya 200, uygulama çevrimdışı | İstek kabul edilmiş olabilir. VM, gateway ve Tailscale hazır olana kadar bekle. |
| Çıkıştan sonra 30 dakika daha açık | İkinci istekte close başlığı eksik olabilir. close_at ve foreground_until alanlarını kontrol et. |
| STOPPING tekrarlanıyor | Compute Engine işlem zamanlarını kontrol et. Bildirim dakikalık denetim nedeniyle gecikebilir. |
| Ağ bekleniyor | Gateway servisinde DNS stub bağlamasını, dış HTTPS ve sağlayıcı oturumunu denetle. |

Acil durumda önce yeni uyandırma isteklerini engelle. Kuyruğu ve etkin işleri kontrol et. Gerekirse zamanlayıcıyı duraklatıp VM’yi durdur. Yeniden devreye alırken önce denetleyiciyi, ardından zamanlayıcıyı ve girişleri doğrula. Güncelleme sorununda son çalışan revizyona tüm trafiği geri yönlendir. Ham ortam dosyalarını ve mesaj gövdelerini sorun raporlarına ekleme.
