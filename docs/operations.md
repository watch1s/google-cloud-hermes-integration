# Operations and Troubleshooting

[Overview](../README.md) · [Setup](setup.md) · [Android](android.md) · [Field notes](field-notes.md) · [Türkçe](tr/isletim.md)

## Telegram commands

| Command | Turkish alias | Action |
|---|---|---|
| `/status` / `/panel` | `/durum` | Shows VM state, lock state, active session countdown, estimated monthly runtime, pending count, and interactive inline buttons (`+30m`, `+1h`, `Stop now`, `Lock`, `Refresh`). Does not wake the VM. |
| `/sleep` | `/uyut` | Requests a safe shutdown. A later message or mobile app open can wake the VM again. |
| `/lock` | `/kilitle` | Requests shutdown and blocks automatic wake requests. Does not prevent authorized manual starts in Google Cloud. |
| `/wake` | `/uyandir` | Clears the lock and requests a VM start. |
| `/stay` | `/tut` | Holds the VM awake for 4 hours (blocks idle/exit auto-shutdown; `/sleep`, `/lock`, monthly limit, and dead-worker fail-safe still apply). |
| `/sethome` | — | Sets the default Hermes chat for scheduled outputs on the gateway side. |

Sleep and lock requests are rejected while pending deliveries remain in the queue; if expired Firestore records leave the counter stale while the queue is empty, it is automatically reconciled to zero. The VM worker reports heartbeat status roughly every 6 seconds. If the last heartbeat is older than 100 seconds, normal shutdown is deferred during transient outages; after 10 minutes (`STALE_FORCE_STOP = 600` in [cloud/policy.py](../cloud/policy.py)) with no heartbeat since start or last beat, the controller allows shutdown so a crashed worker cannot leave the VM running indefinitely. Protecting active jobs relies on `gateway_state.json` staying current; OS-level or Compute Engine forced preemptions/timeouts bypass this check.

## Budget, limits, and data handling

The estimated 150-hour monthly counter resets on the UTC calendar month. Shutdown guardrails—the 15-minute exit timer (`CLOSE_DELAY`) with a 10-minute Telegram warning (`WARN_BEFORE = 5m`), the 2-hour mobile ceiling (`MOBILE_LIMIT`) with a 30-minute active sliding extension (`ACTIVE_EXTEND`), the 4-hour `/stay` hold (`STAY_LIMIT`, button-extendable up to `MAX_EXTEND = 6h`), and the 6-minute Telegram idle timeout (`IDLE`)—keep usage within that 150-hour allowance and can be adjusted in [cloud/policy.py](../cloud/policy.py). The controller only sums observed `RUNNING` intervals; it is not Google Cloud's official billing meter. Track persistent disk, networking, container image storage, and supporting services separately, and note that GCP budget alerts do not automatically stop resources. Review any VM-level `maxRunDuration` limit (e.g., 6 hours) before running long tasks.

Telegram updates can hold message payloads in Firestore until delivery is acknowledged, after which the payload is deleted. The VM's local SQLite table prevents duplicate deliveries. Gateway acceptance does not guarantee a final model reply. When rotating the mobile key, update both the phone macros and the relay's SHA-256 digest together.

## Quick diagnostics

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

The SSH check runs only while the VM is up; the first three commands do not wake the VM.

| Symptom | First check |
|---|---|
| Macro shows *Never run* and no relay log | MacroDroid trigger type, selected app, Usage Access, and battery settings |
| HTTP 403 / 405 | `X-Hermes-Key` value and `POST` method |
| HTTP 423 / 429 | Lock state (`/status`) or 150-hour monthly limit |
| HTTP 409 / 503 | In-flight power transition, Cloud Run IAM roles, and Compute Engine API access |
| HTTP 200 or 202, app stays offline | Wake request was accepted; wait for the VM, gateway, and Tailscale to come online |
| Stays open 30 minutes after leaving app | Missing `X-Hermes-Event: close` header; inspect `close_at` and `foreground_until` in Firestore |
| Stuck in `STOPPING` | Check Compute Engine operation timestamps; notifications follow the 1-minute scheduler cadence |
| Network timeouts inside gateway | Check the `systemd-resolved` stub bind mount in `gateway.service`, outbound HTTPS, and model provider auth |

In an incident, block new wake requests first (e.g., `/lock`), inspect the queue and active jobs, and pause Cloud Scheduler before manually stopping the VM if needed. When restoring service, verify the controller first, then the scheduler, then public ingress. On a bad deployment, route 100% of traffic back to the last working Cloud Run revision. Never attach raw `.env` files or message payloads to bug reports.
