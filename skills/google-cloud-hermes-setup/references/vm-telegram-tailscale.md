# Phase 2: VM Setup, Telegram, Hardening & Tailscale

Connect over IAP only:
```bash
gcloud compute ssh "$INSTANCE" --project="$PROJECT" --zone="$ZONE" --tunnel-through-iap
```
*(If running `gcloud compute ssh` from a host with a custom CA proxy, pass `CLOUDSDK_CORE_CUSTOM_CA_CERTS_FILE`; if an outbound HTTP proxy rejects `wss://tunnel.cloudproxy.app` with 403, run the SSH step from a direct local terminal.)*

## 1. Existing VM Audit (Mandatory Before Installing Anything)

On any VM that already runs Hermes, inspect **all** custom systemd units and loopback listeners first — do **not** assume unit names contain `hermes`:

```bash
ls -la /etc/systemd/system/*.service
ls -la /home/*/.config/systemd/user/*.service 2>/dev/null || true
sudo ss -tlnp | grep -E "8443|9120"
ps aux | grep -Ei "hermes|worker\.py"
```

- If custom unit names exist (e.g., `mybot-gateway.service`, `mybot-delivery.service`) with custom env paths (e.g., `/etc/mybot/`), **do not run `install.sh` verbatim** — it installs `hermes-cloud-gateway.service` and `hermes-cloud-delivery.service`, which will collide on `127.0.0.1:8443`/`9120` and spawn duplicate `/pull` workers.
- **Hardcoded paths in `worker.py`:** `DEFAULT_STATUS = Path("/home/hermes/.hermes/gateway_state.json")` and `DEFAULT_DB = "/var/lib/hermes-delivery/events.sqlite"` have no env-var overrides. Dropping `worker.py` onto a VM with a different Linux user or state directory will either crash opening `DEFAULT_DB` or fail closed (`is_busy() -> True`), silently breaking auto-shutdown.
- Either migrate cleanly (stop/disable old units first, align user/paths) or update only the existing custom units in place.

## 2. Hermes Installation & Model Provider Auth

1. Create non-privileged Linux user `hermes` (`sudo useradd -m -s /bin/bash hermes`).
2. Install Hermes Agent for user `hermes` (reference stack: Hermes v1.0.8, `python-telegram-bot[webhooks]==22.8`, `tornado`).
3. Authenticate with the model provider interactively **as `hermes`** (`sudo -iu hermes ...`) so session tokens remain strictly inside `/home/hermes` (mode `0700`). Never commit session files.
4. Confirm:
   - Binary exists at `/home/hermes/.local/bin/hermes`.
   - Gateway writes `/home/hermes/.hermes/gateway_state.json` (hardcoded `DEFAULT_STATUS` in `worker.py`).
   - Mobile gateway listens on loopback `127.0.0.1:9120` when running.

## 3. Telegram Pairing & Webhook Registration

- **Fresh, unused bot ONLY** (never run against a bot with a live webhook):
  - Run `python3 pair_telegram.py` (interactive `/start <24-hex>` challenge) or `python3 check_telegram.py` (known owner ID) to generate `0600` `~/.config/hermes-cloud/telegram.env`.
- **Register the public webhook on `hermes-relay` (MUST include `callback_query` for `/status` and 10m warning inline buttons):**
  ```bash
  curl -sS -X POST "https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/setWebhook" \
    -H "Content-Type: application/json" \
    -d "{\"url\":\"https://${RELAY_HOST}/telegram\",\"secret_token\":\"${WEBHOOK_SECRET}\",\"allowed_updates\":[\"message\",\"callback_query\"]}"
  ```
- **Verify** with `getWebhookInfo` both before and **after** starting the gateway service to confirm Hermes did not overwrite the external webhook URL with `127.0.0.1`.
- Once online, send `/sethome` in Telegram to bind scheduled output routing on the gateway side.

## 4. Staging Directory, `.env` Files & `install.sh`

Create a restricted staging directory outside Git (`install -d -m 700 /tmp/hermes-stage`) containing `install.sh`, `worker.py`, `gateway.service`, `delivery.service`, plus two `0600` env files:

- **`gateway.env` (`0600`):** `TELEGRAM_BOT_TOKEN`, `TELEGRAM_ALLOWED_USERS`, plus your installed Hermes version's loopback webhook secret/path flags (inspect with `sudo -iu hermes hermes gateway --help` or the existing `gateway.env`; local listener at `127.0.0.1:8443/telegram`, matching `WEBHOOK_SECRET`, external auto-`setWebhook` disabled).
- **`delivery.env` (`0600`):**
  ```dotenv
  CONTROL=https://<hermes-control-host>
  WEBHOOK_SECRET=<same-webhook-secret>
  ```

Run `sudo bash install.sh` from the staging directory, then immediately delete the plaintext staging directory (`rm -rf /tmp/hermes-stage`):
- Creates system user `hermes-delivery` (`--no-create-home --shell /usr/sbin/nologin`).
- Backs up existing `/opt/hermes-cloud/worker.py` and both unit files to `/var/backups/hermes-cloud-<UTC>/` (**note:** `install.sh` does **not** back up `/etc/hermes-cloud/*.env`).
- Preserves existing `/etc/hermes-cloud/*.env` **only when omitted** from `/tmp/hermes-stage` — never leave template `.env` files in the staging directory on upgrades.
- Sets least-privilege permissions:
  - `/etc/hermes-cloud` (`0700 root:root`), `*.env` (`0600 root:root`)
  - `/opt/hermes-cloud` (`0750 root:hermes-delivery`), `worker.py` (`0640 root:hermes-delivery`)
  - `/var/lib/hermes-delivery` (`hermes-delivery:hermes-delivery`, `UMask=0077`, SQLite dedup DB)

## 5. Systemd Hardening Invariants

- **`gateway.service`:**
  - `IPAddressDeny=169.254.169.254/32` blocks the AI agent from querying GCE metadata tokens.
  - Because GCE default DNS uses `169.254.169.254`, `BindReadOnlyPaths=/run/systemd/resolve/stub-resolv.conf:/etc/resolv.conf` routes gateway DNS through local `127.0.0.53` (`systemd-resolved`). **Verify** `systemctl is-active systemd-resolved` and `test -f /run/systemd/resolve/stub-resolv.conf` before enabling!
  - `WorkingDirectory` must exist (`/home/hermes` by default).
- **`delivery.service`:**
  - Runs `/usr/bin/python3 -I /opt/hermes-cloud/worker.py` as `hermes-delivery` (not root).
  - Keeps metadata access enabled for `/identity` OIDC tokens (which auto-refresh on HTTP 401).
  - Uses `ProtectHome=read-only` + `AmbientCapabilities=CAP_DAC_READ_SEARCH` + `CapabilityBoundingSet=CAP_DAC_READ_SEARCH` to read `0600 hermes:hermes` `/home/hermes/.hermes/gateway_state.json` without weakening `gateway.service`'s `UMask=0077`.

## 6. Safe Zero-Cost Cold-Boot Optimization (Debian 12 on `pd-standard`)

A 20 GB `pd-standard` disk provides ~15 baseline read IOPS. Most cold-start delay is Hermes Python startup (~40s) competing with boot services for I/O. Profile first with `systemd-analyze && systemd-analyze blame --no-pager | head -n 20`.

Apply **only** safe, reversible systemd tweaks (use the actual gateway unit name):
```bash
# Disable unused boot-time I/O hogs present on Debian 12 GCE images
sudo systemctl disable --now exim4.service e2scrub_reap.service e2scrub_all.timer nvmf-autoconnect.service

# Prioritize gateway CPU/IO during boot (replace unit name if customized)
sudo mkdir -p /etc/systemd/system/hermes-cloud-gateway.service.d
printf '[Service]\nNice=-5\nIOSchedulingClass=best-effort\nIOSchedulingPriority=0\nIOWeight=1000\nCPUWeight=1000\n' \
  | sudo tee /etc/systemd/system/hermes-cloud-gateway.service.d/10-priority.conf >/dev/null
sudo systemctl daemon-reload
```

**DO NOT:**
- Never disable `google-guest-agent*`, `systemd-resolved`, `ssh`, or `tailscaled`.
- Never edit `/etc/fstab` (e.g., `noatime`) on a remote IAP VM — a typo bricks boot.
- Never run `python3 -m compileall` as `root` against `/home/hermes` — root-owned `.pyc` files break `User=hermes` upgrades.

## 7. Tailscale Serve (Private HTTPS for Hermes Mobile)

1. Install Tailscale on the VM and Android phone, join the same Tailnet, and restrict ACLs to intended devices.
2. Verify Hermes listens on `127.0.0.1:9120`.
3. Configure persistent private HTTPS proxy (keep Funnel OFF):
   ```bash
   sudo tailscale serve --bg http://127.0.0.1:9120
   tailscale serve status
   tailscale funnel status
   ```
4. Pair Hermes Mobile using the `https://<host>.<tailnet>.ts.net` Direct URL while the VM is `RUNNING` before adding MacroDroid automation.
