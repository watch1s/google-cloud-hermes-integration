# Phase 3: Android MacroDroid, Verification & Safe Rollback

## 1. Android Prerequisites

- Tailscale connected on the phone and Hermes Mobile tested over its private HTTPS Direct URL while the VM is `RUNNING`.
- MacroDroid installed, enabled, granted **Usage Access**, and excluded from Android battery optimization / background restriction.
- Never include `X-Hermes-Key` in URLs, screenshots, or exported `.macro` files.

## 2. Two MacroDroid Macros

**Menu pitfall:** Navigate to **Add Macro → Triggers → Applications → Application Launched/Closed** and pick **Hermes Agent**.
- Do **NOT** pick `App Enabled/Disabled` (tracks Android package enabled state; stays *Never run*).
- Do **NOT** pick `App Activity Launched/Closed` (prompts *"Enter Activity Name"* instead of showing apps).

### Macro 1: Wake (`open`)
- **Trigger:** `Application Launched` → **Hermes Agent**
- **Action:** `HTTP Request`
  - Method: `POST` | URL: `https://<relay-host>/wake` | Body: *(empty)* | Timeout: `30s`
  - Header `X-Hermes-Key`: `<raw 64-char hex phone key>` *(no `Bearer ` prefix)*
  - Header `X-Hermes-Event`: `open` *(optional; missing header defaults to `open`)*

### Macro 2: Sleep (`close`) with Screen-Lock Race Fix
Android fires `Application Closed` slightly **before** `Device Locked` / `Screen Off` registers. Using only a trigger-level `Device Unlocked` constraint misses the race and triggers a false shutdown timer whenever the user locks the screen.

- **Trigger:** `Application Closed` → **Hermes Agent** *(no lock constraint needed on the trigger)*
- **Actions (in exact order):**
  1. `Wait Before Next Action`: **2 seconds**
  2. `If` (`Screen On/Off` = **Screen Off**) → `Cancel Macro Actions`
  3. `HTTP Request`:
     - Method: `POST` | URL: `https://<relay-host>/wake` | Body: *(empty)* | Timeout: `30s`
     - Header `X-Hermes-Key`: `<raw 64-char hex phone key>`
     - Header `X-Hermes-Event`: `close` *(exact lowercase)*

- Do **not** add a long timer on the phone. The Cloud Run controller owns the 15-minute `CLOSE_DELAY`, sends a Telegram interactive warning at minute 10 (`WARN_BEFORE = 5m`) with `⏱ +30m`, `⏱ +1h`, `🛑 Stop Now`, and `🔒 Lock`, and silently cancels the shutdown if Hermes reopens within 10 minutes.
- Do **not** create a periodic `present` macro (`policy.py` ignores `present`).

## 3. End-to-End Verification Checklist

Start from a `TERMINATED`, unlocked VM (`/status` in Telegram — note `/status` never wakes the VM):

1. **Telegram control panel:** Send `/status` or `/panel`. Confirm English status line and inline buttons (`🟢 Start`, `🔒 Lock`, `🔄 Refresh`) appear.
2. **Real Android open (do NOT use MacroDroid "Test Actions"):** Tap Hermes Agent normally. Confirm:
   - `hermes-relay` logs `POST /wake` with `HTTP 202`.
   - GCE VM transitions `TERMINATED` → `RUNNING` (~12–20s) and gateway connects over Tailscale (~60–90s cold start on `pd-standard`).
   - Send a short message in Hermes Mobile and receive a reply.
3. **Screen-lock check:** While Hermes is open, lock the phone screen. Confirm **no** `POST /wake` (`close`) arrives in `hermes-relay` logs.
4. **App exit + silent cancel (<10 min):** Return to Android home screen. Confirm `POST /wake` (`HTTP 202`) arrives and Firestore `system/state` sets `close_at`. Reopen Hermes within 10 minutes and confirm `close_at` clears without any Telegram warning.
5. **10-minute warning & buttons:** Leave Hermes again and stay out past minute 10. Confirm Telegram sends `⏳ Hermes will shut down in ~5 min.` with inline buttons. Test `⏱ +30m` / `⏱ +1h` (or `🛑 Stop Now`) and confirm the message edits in place with the updated deadline or stops the VM to `TERMINATED` with a Google-confirmed stop notification.

### Diagnostic Commands (Do Not Wake the VM)

```bash
gcloud compute instances describe "$INSTANCE" --project="$PROJECT" --zone="$ZONE" \
  --format='value(status,lastStartTimestamp,lastStopTimestamp,scheduling.maxRunDuration.seconds)'

gcloud scheduler jobs describe hermes-tick --project="$PROJECT" --location="$REGION" \
  --format='yaml(state,lastAttemptTime,status)'

gcloud logging read 'resource.type="cloud_run_revision" AND resource.labels.service_name="hermes-relay" AND httpRequest.requestUrl:"/wake"' \
  --project="$PROJECT" --freshness=10m --limit=10 --format='value(timestamp,httpRequest.status)'
```

| HTTP Status on `/wake` | Meaning |
|---|---|
| `200` / `202` | Accepted (`running`, `starting`, `queued`, `scheduled`, or `stay_active`) |
| `403` | Header name mismatch (`PHONE_KEY_HEADER`) or bad `X-Hermes-Key` / trailing newline in `PHONE_SHA256` |
| `423` | `/lock` active — unlock via Telegram `/wake` or inline `🔓 Unlock` |
| `429` | 150-hour monthly allowance reached |
| `409` / `503` | In-flight power transition, Compute IAM missing, or GCP API check failed |

## 4. Safe Cloud Run Upgrade & Instant Rollback

Before deploying updates to an existing live setup:
1. Record last-known-good revisions, concurrency/scale, service account, and live env vars:
   ```bash
   gcloud run services describe hermes-control --project="$PROJECT" --region="$REGION" \
     --format='yaml(status.latestReadyRevisionName,spec.template.metadata.annotations,spec.template.spec.containerConcurrency,spec.template.spec.serviceAccountName,spec.template.spec.containers[0].env)'
   gcloud run services describe hermes-relay --project="$PROJECT" --region="$REGION" \
     --format='yaml(status.latestReadyRevisionName,spec.template.spec.containers[0].env)'
   ```
2. **Never redeploy `hermes-relay`** unless relay code changed AND you verified exact live phone header names (`PHONE_KEY_HEADER` / `PHONE_EVENT_HEADER`). Controller-only changes (`policy.py`, Telegram UI, timers) only require deploying `hermes-control`.
3. Confirm `pending == 0` (send `/status` in Telegram — `Pending 0` — or inspect Firestore document `system/state`). If `pending > 0`, let the VM drain the queue first (or pause `hermes-tick` during cutover).
4. **Upgrade image WITHOUT `--set-env-vars`** (using `--set-env-vars` replaces and wipes existing custom env vars; use `--update-env-vars` only if adding/changing specific keys):
   ```bash
   gcloud run deploy hermes-control \
     --project="$PROJECT" --region="$REGION" \
     --image="${REGION}-docker.pkg.dev/${PROJECT}/${REPOSITORY}/${IMAGE_NAME}:${NEW_TAG}" \
     --quiet
   ```
   Verify the new revision serves 100% traffic (never split) and retains `maxScale=1`, `containerConcurrency=1`, and `--no-allow-unauthenticated`.
5. **Instant rollback** if anything breaks:
   ```bash
   gcloud run services update-traffic <service> \
     --to-revisions=<last-good-revision>=100 \
     --project="$PROJECT" --region="$REGION" --quiet
   ```
