# İşletim ve sorun giderme

[Genel bakış](../../README.tr.md) · [Kurulum](kurulum.md) · [Telefon](telefon.md) · [Deneyimler](deneyimler.md) · [English](../operations.md)

## Telegram komutları

| Komut | Türkçe karşılık | İşlev |
|---|---|---|
| `/status` | `/durum` | VM durumunu, kilidi, tahmini aylık süreyi ve bekleyen teslimat sayısını gösterir. VM’yi uyandırmaz. |
| `/sleep` | `/uyut` | Güvenli kapanış ister. Sonraki mesaj veya mobil açılış tekrar uyandırabilir. |
| `/lock` | `/kilitle` | Kapanış ister, yeni otomatik açılışları engeller. Google Cloud üzerinden yetkili elle başlatmayı engellemez. |
| `/wake` | `/uyandir` | Kilidi kaldırır ve başlatma ister. |
| `/sethome` | — | Hermes tarafında zamanlanmış çıktıların varsayılan sohbetini seçer. |

Bekleyen teslimat varsa uyku ve kilit isteği reddedilir. Teslimat tamamlandığında yeniden dene. İşçi yaklaşık 6 saniyede bir durum bildirir. Son sinyal 100 saniyeden eskiyse kapanış ertelenir. ACTIVE işlerin korunması gateway_state.json bilgisinin güncel olmasına bağlıdır. İşletim sistemi veya VM düzeyindeki zorunlu kesintiler bu korumayı aşabilir.

## Maliyet ve veri

Tahmini 150 saatlik sayaç UTC ayına göre yenilenir; 60 saniyelik çıkış sayacı, 30 dakikalık mobil üst sınır ve 6 dakikalık Telegram boşta kalma süresi bu aylık kotayı korumak için konulan kısıtlamalardır ve gerektiğinde [cloud/policy.py](../../cloud/policy.py) üzerinden değiştirilebilir. Araç RUNNING gözlemlerini toplar. Bu, sağlayıcının fatura ölçümü değildir. VM durduğunda disk, ağ, imaj saklama ve yardımcı hizmetlerin maliyetlerini ayrıca izle. Bütçe uyarısı otomatik kesinti sağlamaz. Deneme kurulumunda açılış başına bir saatlik zorunlu durdurma ayarı kullanıldı. Uzun işler için VM’nin kendi süre politikasını kontrol et.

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
