# Set up an on-demand Hermes VM

[Overview](../README.md) · [Android](android.md) · [Operations](operations.md) · [Field notes](field-notes.md) · [Türkçe](tr/kurulum.md)

Start with a dedicated project, a working Hermes Agent installation, a private Telegram bot and a Google Cloud billing account. Check your available credits and set budget alerts before starting the VM. You can test the policy offline first.

## 1. Separate the public relay from VM control

1. Prepare a Linux VM with 4 GB RAM and a persistent disk. The [controller](../cloud/app.py) defaults to `hermes-agent` in `us-central1-a` and can be overridden with optional `INSTANCE` and `ZONE` environment variables. Use IAP for SSH and restrict TCP 22 to the IAP source range. Keep gateway ports private. Allow outbound HTTPS and DNS.
2. Enable Compute Engine, Cloud Run, Firestore, Cloud Scheduler, Secret Manager, Cloud Build and Artifact Registry. Create the default Firestore database in Native mode. The service stores state in `system/state` and Telegram updates in `updates`. Review retention before enabling TTL on `expires`; if expired jobs leave `pending` above zero while the queue is empty, `/pull` and `/sleep`/`/lock` automatically reconcile it back to zero.
3. Keep the Telegram bot token, webhook secret and phone key separate. Generate 32 random bytes for the phone key and encode them as 64 lowercase hex characters. Store that text without a trailing newline in Secret Manager. Hash the **text** with SHA-256 for the relay. Keep the original value on the phone.
4. Build the [Dockerfile](../cloud/Dockerfile) with only `cloud/` as the build context. Set PROJECT, REPOSITORY and TAG in your shell first.

```bash
gcloud builds submit cloud --project="$PROJECT" \
  --tag="us-central1-docker.pkg.dev/$PROJECT/$REPOSITORY/hermes:$TAG"
```

Deploy the controller first, then the relay. Both use the same image. OWNER is the numeric Telegram owner ID. CONTROL is the controller’s HTTPS service URL without a trailing slash. Inject secrets through Secret Manager.

| Service | Configuration | Access |
|---|---|---|
| hermes-control | MODE=control, PROJECT, OWNER, BOT_TOKEN (optional: ZONE, INSTANCE) | Require IAM. Grant the runtime identity Firestore access and get/start/stop on the target VM. |
| hermes-relay | MODE=relay, CONTROL, OWNER, WEBHOOK_SECRET, PHONE_SHA256 | Public entry points POST /wake and /telegram authenticate requests in the app (valid secret with ignored/non-text Telegram updates returns HTTP 200 to avoid retry loops). Grant the relay identity permission to invoke the controller. |

Use one controller instance, concurrency one and one Gunicorn worker. The state lock is process-local. Drain pending work before upgrades and avoid split traffic. The VM worker and scheduler also require permission to invoke the controller. These invoker grants cover the whole service. Schedule an authenticated POST to CONTROL/tick every minute with the controller base URL as the OIDC audience.

## 2. Connect Hermes and Telegram

If you adapt an existing installation, check the service names, environment file paths and phone headers before deploying. A mismatch can leave duplicate workers running or prevent phone requests from reaching the controller.

- Install Hermes for the Linux user `hermes`. Authenticate interactively with a supported model provider as that user. Never commit session files. Tested with Hermes v1.0.8, python-telegram-bot[webhooks] 22.8, and Tornado.
- Review [gateway.service](../gateway.service) and [delivery.service](../delivery.service). Set WorkingDirectory to an existing workspace. The default is /home/hermes. Keep the systemd-resolved stub working when blocking gateway access to the metadata IP.
- For an unused dedicated bot, run either [check_telegram.py](../check_telegram.py) with a known owner ID or [pair_telegram.py](../pair_telegram.py) for a private challenge. They create a local telegram.env file. Do not run them against a live webhook.
- Prepare a restricted directory outside Git containing install.sh, worker.py, both service units and two private files with mode 0600. Put TELEGRAM_BOT_TOKEN, TELEGRAM_ALLOWED_USERS and your version’s webhook settings in gateway.env. Set CONTROL and WEBHOOK_SECRET in delivery.env. The local gateway must validate the same secret at 127.0.0.1:8443/telegram. Register the public relay’s /telegram URL with Telegram using a matching secret_token. Verify the gateway does not replace that registration.
- Review [install.sh](../install.sh) before running `sudo bash install.sh` from the staging directory. It installs and restarts the two services. It assumes Hermes and the cloud resources already exist.

## 3. Configure Android

Join the VM and phone to your private Tailscale network. Restrict access to the intended devices. Confirm the authenticated Hermes gateway listens on 127.0.0.1:9120. On the VM run `sudo tailscale serve --bg http://127.0.0.1:9120` and inspect `tailscale serve status`. Use the resulting private HTTPS URL in Hermes Mobile’s Direct connection. Keep Funnel off. Test with the VM running before adding automation.

In MacroDroid choose **Applications → Application Launched/Closed**, then select Hermes Agent. If you see “Enter Activity Name”, go back. App Activity Launched/Closed tracks an individual Android activity. App Enabled/Disabled tracks a different system setting.

| Macro | Trigger | X-Hermes-Event |
|---|---|---|
| Wake | Application Launched | open |
| Sleep | Application Closed | close |

Both macros send an empty POST to `https://<relay-host>/wake` with the same **X-Hermes-Key** header. Use the original phone key without a Bearer prefix. A missing event header defaults to open. The controller owns the timer, so send close immediately. Never share macro exports or screenshots containing credentials.

## 4. Verify before relying on it

Start with a stopped, unlocked VM. Open Hermes without any Telegram commands, wait for a reply, then return to the home screen. Look for two POSTs and check the VM state. Keep Hermes closed until you see TERMINATED.

```bash
gcloud logging read 'resource.type="cloud_run_revision" AND resource.labels.service_name="hermes-relay" AND httpRequest.requestUrl:"/wake"' \
  --project="$PROJECT" --freshness=10m --limit=10 --format='value(timestamp,httpRequest.status)'
gcloud compute instances describe hermes-agent --project="$PROJECT" --zone=us-central1-a \
  --format='value(status,lastStartTimestamp,lastStopTimestamp)'
```

No POST usually points to the trigger or phone permissions. Check the key for 403, the lock for 423 and the monthly allowance for 429. HTTP 202 means the request was accepted. Wait for the gateway before resending a stuck message to avoid duplicate work.

Telegram commands are `/status` (checks status without waking), `/sleep` (requests safe shutdown), `/lock` (blocks automatic wake), and `/wake` (unlocks and starts the VM). Turkish aliases (`/durum`, `/uyut`, `/kilitle`, `/uyandir`) are also accepted. See [operations](operations.md) for full details and troubleshooting. A stale heartbeat, pending delivery, or active agent can delay shutdown. Check any independent VM runtime limits before starting long tasks.
