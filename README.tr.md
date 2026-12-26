# Google Cloud üzerinde Hermes Agent

[English](README.md) · **Türkçe** · [Kurulum](docs/tr/kurulum.md) · [Ajan Skill](skills/google-cloud-hermes-setup/SKILL.md) · [Telefon](docs/tr/telefon.md) · [İşletim](docs/tr/isletim.md) · [Deneyimler](docs/tr/deneyimler.md)

**Telefonda Hermes’i açınca 4 GB’lık makine uyanıyor. Uygulamadan çıkınca 15 dakikalık sayaç başlıyor: 10 dakika içinde geri dönmezsen Telegram’dan `+30m` / `+1h` / `Stop Now` / `Lock` butonlu bildirim geliyor.** Ajan hâlâ çalışıyorsa iş bitene kadar beklenir. Telegram’da `/status` veya `/panel` yazarak oturumu istediğin an tek dokunuşla yönetebilirsin.

Bu depo, Hermes Agent’ı Google Cloud üzerinde talep üzerine çalıştıran sistemin kaynak kodunu, işletim rehberini ve gerçek test notlarını bir araya getiriyor. Sistem, Google AI Pro aboneliğine dahil olan aylık 10 ABD doları Google Cloud kredisiyle kuruldu; amaç sunucuyu gün boyu açık bırakmadan telefondan asistana ulaşmak.

[Google’ın açıkladığı koşullara](https://support.google.com/googleone/answer/14534406?hl=tr) göre bu kredi Google Developer Program Premium üzerinden sunuluyor. Etkin Google AI Pro üyeliği geliştirici profiline bağlı olmalı. Aile paylaşımı bu avantajı kapsamıyor. Kredi aylık harcamayı sınırlamaz. Model erişimi ayrı bir hesap üzerinden yapılıyor.

## Hangi durumlarda verimsiz olabilir?

Bu düzen aralıklı kullanım için tasarlandı. Sürekli açık bir makineyle tam bir fatura dönemi boyunca karşılaştırılmadı; hangi seçeneğin daha ekonomik olacağı kullanım alışkanlığına bağlı. Mesaj göndermeseniz bile uygulamayı açmak makineyi başlatır. Sık ve kısa ziyaretlerde tekrar tekrar açılış bekleyebilirsiniz. Makine kapalıyken de disk maliyeti sürer.

Anında yanıt bekliyorsanız açılış gecikmesini hesaba katın. Makine kapalıyken kendi içinde zamanlanmış görevler de çalışamaz.

## Gerçek telefon denemesi

**Telefon testinde** açılış isteğinden yaklaşık 12 saniye sonra VM çalışıyordu. Ana ekrana döndükten 60 saniye sonra kapanış başladı, 47 saniye sonra tamamlandı. Hermes’in bağlanması VM açılışından daha uzun sürebilir.

## Nasıl çalışıyor?

```mermaid
flowchart LR
    A[Android · MacroDroid] -->|POST /wake| R[Cloud Run · relay]
    T[Telegram] -->|POST /telegram| R
    R -->|IAM| C[Cloud Run · control]
    S[Cloud Scheduler] -->|/tick| C
    C <--> F[(Firestore)]
    C -->|Başlat / durdur| V[Compute Engine · 4 GB]
    V -->|/pull · iş durumu| C
    H[Hermes Mobile] <-->|Tailscale HTTPS| V
```

MacroDroid yalnızca açılışı ve çıkışı bildirir. Mobil sohbet özel Tailscale bağlantısından geçer. Telegram mesajı ise makine kapalıyken Firestore kuyruğunda bekleyebilir. Mobil uygulamada bağlantı kurulmadan gönderilen bir mesaj için aynı teslim garantisi yoktur.

| Olay | Sonuç |
|---|---|
| Hermes ön plana gelir | Açılış istenir. Mobil oturum süresi 2 saat (`MOBILE_LIMIT`) olur; ajan çalıştıkça 30 dakikalık kayan pencereyle (`ACTIVE_EXTEND`) uzar. |
| Ana ekrana dönülür | İlk geçerli çıkıştan 15 dakika (`CLOSE_DELAY`) sonra güvenli kapanış kontrol edilir; 10. dakikada (5 dk kala) Telegram’dan uzatma/kapatma butonlu bildirim gelir. |
| 10 dk dolmadan geri dönülür | Bekleyen kapanış bildirim atmadan sessizce iptal edilir. |
| Çıkış kaybolur | Son açılıştan 2 saat (veya son aktif işten 30 dakika) sonra kapanır; bitime 5 dk kala Telegram uyarısı gelir. |
| Yalnız Telegram kullanılır | İş bittikten sonra 6 dakika boşta kalınca kapanış değerlendirilir; `/panel` veya `/stay` (`/tut`) ile tek tıkla uzatılabilir. |
| Ajan meşgul, kuyruk dolu veya durum bilgisi eski | Normal kapanış ertelenir (işçi 10 dk boyunca tamamen sessiz kalırsa fail-safe devreye girer). |

> **Sınırlar nasıl ayarlandı?** 15 dakikalık çıkış sayacı (`CLOSE_DELAY`) + 10. dakikada etkileşimli uyarı (`WARN_BEFORE = 5 dk`), 2 saatlik mobil taban (`MOBILE_LIMIT`) + 30 dakikalık aktif kayan pencere (`ACTIVE_EXTEND`), 4 saatlik `/stay` (`STAY_LIMIT`, butonlarla en fazla 6 saate uzatılabilir) ve 6 dakikalık Telegram boşta kalma süresi (`IDLE`), aylık 10 dolarlık krediyi korumak için konulan **150 saatlik aylık çalışma sınırına** göre dengelendi. İhtiyacına göre tüm sabitleri [cloud/policy.py](cloud/policy.py) içinden değiştirebilirsin.

## Nereden başlamalı?

1. [Kurulum ve izinler](docs/tr/kurulum.md) — Google Cloud, Hermes, OpenAI oturumu ve Tailscale.
2. [Ajan Kurulum Skill’i (İngilizce)](skills/google-cloud-hermes-setup/SKILL.md) — Başka bir yapay zekâ ajanının (Antigravity, Claude Code, Codex, Gemini CLI) tüm sistemi sıfırdan kurabilmesi için taşınabilir `SKILL.md` + referans kılavuzları.
3. [Telefon kurulumu](docs/tr/telefon.md) — iki MacroDroid makrosu ve uçtan uca deneme.
4. [İşletim rehberi](docs/tr/isletim.md) — Telegram komutları, maliyet sınırları ve sorun giderme.
5. [Deneyim günlüğü](docs/tr/deneyimler.md) — kararlar, hatalar ve gerçek zaman kayıtları.

## Çevrimdışı doğrulama

Depo kökünde Python 3.12+ ile çalıştırılabilir. Bulut hesabı ve API anahtarı gerekmez.

```bash
python3 -m unittest discover -v -p "test_*.py"
```

[Politika](cloud/policy.py) ve [testler](test_policy.py) zaman sınırlarını, yetkilendirmeyi ve kuyruk kurallarını içerir. [Cloud Run uygulaması](cloud/app.py) iki rolü aynı kaynaktan çalıştırır. [VM işçisi](worker.py) Telegram teslimini ve iş durumunu yönetir.

**Kapsam.** Bu bir kurulum arşividir. Bulut kaynaklarının oluşturulması, cihaz eşleştirmesi ve hesap girişleri elle yapılır. Canlı sırlar, özel notlar, sohbet geçmişi ve MacroDroid dışa aktarımları dahil değildir. Aylık 150 saat uygulama içi bir sınırdır. 10 doların altında kalma garantisi vermez.

**Lisans.** [MIT Lisansı](LICENSE) altında yayımlanmıştır.
