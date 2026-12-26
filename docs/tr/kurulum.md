# Kurulum haritası

[Genel bakış](../../README.tr.md) · [Telefon](telefon.md) · [İşletim](isletim.md) · [Deneyimler](deneyimler.md) · [English](../setup.md)

Bu rehber çalışan sistemin bileşenlerini yeniden kurmak içindir. Boş projeden otomatik kurulum yapmaz. Canlı bir botun webhook’unu değiştirmeden önce ayrı bir deneme botuyla başla.

## 1. Google Cloud sınırları

- Ayrı bir proje, izole VPC, 4 GB Linux VM ve kalıcı disk hazırla. [cloud/app.py](../../cloud/app.py) varsayılan olarak `hermes-agent` makinesini ve `us-central1-a` bölgesini kullanır; farklı seçimler için `INSTANCE` ve `ZONE` ortam değişkenlerini tanımlayabilirsin.
- Genel internetten VM’ye giriş açma. Yönetim için yalnız IAP kaynak aralığından (35.235.240.0/20) hedef VM’ye TCP 22 izni tanımla. SSH yetkisini kullanıcıyla sınırla. DNS ve dışarı HTTPS erişimini sağla.
- Compute Engine, Cloud Run, Firestore, Scheduler, Secret Manager, Cloud Build ve Artifact Registry hizmetlerini hazırla. Firestore varsayılan veritabanını Native modda oluştur. Denetleyici `system/state` belgesini ve `updates` koleksiyonunu kullanır. İşlenen güncellemeler için `expires` alanına TTL tanımla; süresi dolan kayıtlar yüzünden `pending` sayacı kayarsa `/pull` ile `/sleep`/`/lock` kuyruk boşken sayacı otomatik sıfırlar.
- Bot anahtarı, webhook sırrı ve mobil anahtar birbirinden bağımsız olmalı. Mobil anahtarı 32 rastgele baytın küçük harfli onaltılık gösterimi olarak üret. Secret Manager’a satır sonu olmadan kaydet. Relay için bu 64 karakterlik metnin SHA-256 özetini kullan.

## 2. Kim hangi kaynağa erişiyor?

| Kimlik | Gereken erişim |
|---|---|
| Relay | Özel denetleyiciyi çağırma, kendi webhook sırrını okuma |
| Denetleyici | Hedef VM için get/start/stop, Firestore okuma ve yazma, bildirim botu sırrını okuma |
| VM işçisi | Denetleyiciyi kendi hizmet hesabının kimlik belirteciyle çağırma |
| Scheduler | Denetleyiciyi OIDC ile çağırma |

Denetleyiciyi anonim çağrılara kapat. Cloud Run çağırma yetkisi hizmet genelinde geçerlidir. Bu kod iç yollar için ayrı IAM politikaları uygulamaz. VM’ye proje yöneticisi yetkisi verme. Uzun ömürlü hizmet hesabı anahtarı taşımaya gerek yok.

## 3. Cloud Run

İki hizmet [aynı Dockerfile](../../cloud/Dockerfile) ile oluşturulabilir. Derleme bağlamı olarak yalnızca `cloud/` kullan. Aşağıdaki komutta proje ile mevcut Artifact Registry deposunu kendi ortamında tanımla.

```bash
gcloud builds submit cloud --project="$PROJECT" \
  --tag="us-central1-docker.pkg.dev/$PROJECT/$REPOSITORY/hermes:$TAG"
```

| Hizmet | Yapılandırma |
|---|---|
| hermes-control | MODE=control, PROJECT, OWNER, BOT_TOKEN (isteğe bağlı: ZONE, INSTANCE) |
| hermes-relay | MODE=relay, OWNER, CONTROL, WEBHOOK_SECRET, PHONE_SHA256 |

OWNER sayısal Telegram kullanıcı kimliği, CONTROL özel denetleyicinin HTTPS kök adresidir. Sonunda eğik çizgi kullanma. BOT_TOKEN ve WEBHOOK_SECRET değerlerini Secret Manager üzerinden bağla. MODE için yalnız `relay` değeri dış giriş rolünü seçer.

Önce denetleyiciyi dağıt. En fazla bir örnek, tek eşzamanlı istek ve tek Gunicorn işçisi kullan. Uygulamanın kilidi süreç içindedir. Revizyonlar arasında trafiği bölme. Güncellemeden önce kuyruğu boşalt. Ardından relay’i dağıt. Herkese açık relay yalnız POST /telegram ve POST /wake yollarını sunar. Denetleyici /enqueue, /phone-wake, /pull ve /tick yollarını sunar.

Cloud Scheduler’da `hermes-tick` adlı dakikalık POST görevi oluştur. Hedef CONTROL/tick, OIDC audience ise CONTROL kök adresidir. Görev makinenin durumunu uzlaştırır. Zamanlanmış Hermes işlerini kendi başına çalıştırmaz.

## 4. VM ve Telegram

1. Linux üzerinde hermes kullanıcısını, systemd-resolved hizmetini ve Hermes’i hazırla. Referans ortamda Hermes v1.0.8, python-telegram-bot[webhooks] 22.8 ve Tornado kullanıldı. Servis yollarını kendi kurulumuna göre doğrula. [Gateway birimi](../../gateway.service) çalışma dizini olarak /home/hermes bekler. Gerekirse bunu mevcut bir çalışma diziniyle değiştir.
2. Hermes’in sağlayıcı oturumunda desteklenen OpenAI hesabıyla etkileşimli giriş yap. Oturumu hermes kullanıcısında tut. Hesap izinleri ve kullanım limitleri bu kurulumun dışındadır. Canlı oturum dosyalarını Git’e kopyalama.
3. Yalnız yeni, boş ve başka istemcisi olmayan bir bot için [check_telegram.py](../../check_telegram.py) veya [pair_telegram.py](../../pair_telegram.py) çalıştır. İlki kimliği elle alır, ikincisi tek kullanımlık özel mesajla eşleştirir. İkisi de çalıştıran kullanıcının ~/.config/hermes-cloud/telegram.env dosyasını oluşturur. Etkin botta tekrar çalıştırma.
4. Depo dışında, erişimi sınırlı bir hazırlık dizinine install.sh, worker.py ve iki .service dosyasını al. Burada 0600 izinli gateway.env ve delivery.env hazırla. Gateway için TELEGRAM_BOT_TOKEN, TELEGRAM_ALLOWED_USERS ve kurulu Hermes sürümünün webhook ayarlarını tanımla. İşçi için CONTROL ve WEBHOOK_SECRET gerekir. Gateway aynı sırrı doğrulamalı ve 127.0.0.1:8443/telegram üzerinde dinlemeli. Telegram’ın dış webhook hedefi relay adresinin /telegram yoludur. Telegram secret_token ile relay WEBHOOK_SECRET eşleşmeli. İki bileşenin webhook kaydını birbirinin üzerine yazmadığını denetle.
5. [install.sh](../../install.sh) dosyasını inceleyip hazırlık dizininde sudo bash install.sh çalıştır. Betik servis dosyalarını ve ortam dosyalarını kurar, iki servisi yeniden başlatır. Hermes’i veya Google Cloud kaynaklarını kurmaz.

## 5. Özel mobil bağlantı

Telefonda ve VM’de aynı özel Tailscale ağına katıl. Erişimi gerekli cihazlarla sınırla. Hermes mobil ağ geçidinin 127.0.0.1:9120 üzerinde çalıştığını doğrula. VM’de HTTPS Serve için kullanılan komut aşağıdadır.

```bash
sudo tailscale serve --bg http://127.0.0.1:9120
tailscale serve status
```

Funnel açma. Sertifika kaydında cihazın DNS adı görünebilir. Hermes Mobile → Direct alanına Serve tarafından verilen HTTPS adresini gir ve Hermes kimlik doğrulamasını tamamla. [Telefon testine geç](telefon.md).
