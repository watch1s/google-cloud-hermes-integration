# Phase 1: GCP Provisioning & Budget Hygiene

Validate each leaf command with `gcloud help <command>` before executing and obtain explicit user approval before billing, API enablement, IAM changes, or destructive commands.

## 1. Pre-Flight Budget & Always Free Checks

Before creating any VM or disk:
1. Verify billing credit (e.g., $10/mo Google AI Pro / Developer Program Premium) is active and set Billing Budget Alerts (50%, 80%, 100%). Budget alerts do **not** stop resources.
2. Check **billing-account-wide** `pd-standard` usage across all projects on the same billing account. GCP Always Free grants **30 GB-month total per billing account**, not per project:
   ```bash
   gcloud billing projects list --billing-account="$BILLING_ACCOUNT" --format='value(projectId)' --quiet
   # For each active project:
   gcloud compute disks list --project="$OTHER_PROJECT" --format='table(name,zone.basename(),type.basename(),sizeGb)' --quiet
   ```
   - If 0 GB is used elsewhere: 20–30 GB `pd-standard` in `us-central1` stays at $0/mo.
   - If another project already uses ≥ 30 GB: use **20 GB `pd-standard`** (~$0.80/mo; persistent disks cannot be shrunk later).
3. Avoid budget-destroying add-ons: **never** reserve a static external IPv4 (~$7.30/mo when stopped), Cloud NAT (~$32/mo), Serverless VPC Connector (~$14+/mo), or `pd-ssd` (~$3.40–$5.10/mo). Use an ephemeral external IPv4 ($0 while `TERMINATED`).

## 2. Shell Variables & Required APIs

```bash
export PROJECT="<gcp-project-id>"
export REGION="us-central1"
export ZONE="us-central1-a"
export INSTANCE="hermes-agent"
export REPOSITORY="hermes"
export IMAGE_NAME="bot"
export TAG="v1"
export OWNER="<numeric-telegram-user-id>"
```

Enable required APIs:
```bash
gcloud services enable \
  compute.googleapis.com \
  run.googleapis.com \
  firestore.googleapis.com \
  cloudscheduler.googleapis.com \
  secretmanager.googleapis.com \
  cloudbuild.googleapis.com \
  artifactregistry.googleapis.com \
  iap.googleapis.com \
  iam.googleapis.com \
  --project="$PROJECT" --quiet
```

## 3. Firestore Native Database & TTL

Create `(default)` in the same region as Cloud Run (`us-central1`) to avoid cross-region egress and stay in the free tier:

```bash
gcloud firestore databases create \
  --database="(default)" \
  --location="$REGION" \
  --type=firestore-native \
  --project="$PROJECT" --quiet

gcloud firestore fields ttls update expires \
  --collection-group=updates \
  --enable-ttl \
  --project="$PROJECT" --quiet
```

- Collections used by `cloud/app.py`: `system/state` (controller state & monthly runtime counter) and `updates/<update_id>` (7-day dedup & queued Telegram payloads).
- If TTL removes an expired document while `pending > 0`, `/pull`, `/sleep`, `/lock`, and the 24-item queue guard automatically reconcile `pending` back to `0`.

## 4. Three Independent Secrets (No Trailing Newlines)

Keep the Telegram bot token, Telegram webhook secret, and Android phone key completely separate. Always use `printf '%s'` — a trailing newline breaks `hmac.compare_digest` and `len(value) == 64`.

```bash
for s in telegram-bot-token telegram-webhook-secret hermes-phone-key; do
  gcloud secrets create "$s" --replication-policy="automatic" --project="$PROJECT" --quiet
done

# 1) BotFather token
printf '%s' "$TELEGRAM_BOT_TOKEN" | \
  gcloud secrets versions add telegram-bot-token --data-file=- --project="$PROJECT" --quiet

# 2) Webhook secret (A-Za-z0-9_-, 1-256 chars)
WEBHOOK_SECRET=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32), end="")')
printf '%s' "$WEBHOOK_SECRET" | \
  gcloud secrets versions add telegram-webhook-secret --data-file=- --project="$PROJECT" --quiet

# 3) Phone key: 32 random bytes -> 64 lowercase hex chars
# CRITICAL: cloud/policy.py hashes the 64-char ASCII hex TEXT (not raw bytes)
PHONE_KEY=$(python3 -c 'import secrets; print(secrets.token_hex(32), end="")')
PHONE_SHA256=$(printf '%s' "$PHONE_KEY" | sha256sum | awk '{print $1}')
printf '%s' "$PHONE_KEY" | \
  gcloud secrets versions add hermes-phone-key --data-file=- --project="$PROJECT" --quiet
```

Store raw `PHONE_KEY` only in Secret Manager and on the phone; give `hermes-relay` only `PHONE_SHA256`.

## 5. Least-Privilege Service Accounts & IAM

Create four dedicated service accounts (zero static JSON keys):

```bash
for sa in hermes-control hermes-relay hermes-scheduler hermes-vm; do
  gcloud iam service-accounts create "$sa" --project="$PROJECT" --quiet
done
```

| Service Account | Required Grants | Must NOT Have |
|---|---|---|
| `hermes-control` | `roles/datastore.user` (project), `roles/secretmanager.secretAccessor` (on `telegram-bot-token` only), custom role `hermesVmPower` (`compute.instances.get`, `compute.instances.start`, `compute.instances.stop` scoped to target VM) | Access to `telegram-webhook-secret` or `hermes-phone-key`, `roles/editor` |
| `hermes-relay` | `roles/secretmanager.secretAccessor` (on `telegram-webhook-secret` only), `roles/run.invoker` (on `hermes-control` service) | Compute, Firestore, or `telegram-bot-token` access |
| `hermes-scheduler` | `roles/run.invoker` (on `hermes-control` service) | Any other role |
| `hermes-vm` | `roles/run.invoker` (on `hermes-control` service) | Compute, Firestore, Secret Manager, or `roles/editor` |

Create the custom VM power role:
```bash
gcloud iam roles create hermesVmPower \
  --project="$PROJECT" \
  --title="Hermes VM Power" \
  --permissions="compute.instances.get,compute.instances.start,compute.instances.stop" \
  --stage=GA --quiet
```

Grant Firestore and Secret Manager access:
```bash
gcloud projects add-iam-policy-binding "$PROJECT" \
  --member="serviceAccount:hermes-control@${PROJECT}.iam.gserviceaccount.com" \
  --role="roles/datastore.user" --quiet

gcloud secrets add-iam-policy-binding telegram-bot-token \
  --project="$PROJECT" \
  --member="serviceAccount:hermes-control@${PROJECT}.iam.gserviceaccount.com" \
  --role="roles/secretmanager.secretAccessor" --quiet

gcloud secrets add-iam-policy-binding telegram-webhook-secret \
  --project="$PROJECT" \
  --member="serviceAccount:hermes-relay@${PROJECT}.iam.gserviceaccount.com" \
  --role="roles/secretmanager.secretAccessor" --quiet
```

## 6. Artifact Registry, Cleanup Policy & Cloud Build

Artifact Registry Always Free storage is **0.5 GB**. Configure a cleanup policy immediately so old builds do not silently exceed 0.5 GB:

```bash
gcloud artifacts repositories create "$REPOSITORY" \
  --repository-format=docker \
  --location="$REGION" \
  --project="$PROJECT" --quiet
```

Keep at most the 2 most recent tagged images (current + 1 rollback) and purge untagged digests. **Important:** a `KEEP`-only policy deletes nothing — pair a `DELETE` rule with a `KEEP` rule and pass `--no-dry-run` after previewing:
```bash
cat <<'EOF' > /tmp/ar-cleanup.json
[
  {"name": "delete-old", "action": {"type": "Delete"}, "condition": {"olderThan": "86400s"}},
  {"name": "keep-recent", "action": {"type": "Keep"}, "mostRecentVersions": {"keepCount": 2}}
]
EOF
gcloud artifacts repositories set-cleanup-policies "$REPOSITORY" \
  --project="$PROJECT" --location="$REGION" \
  --policy=/tmp/ar-cleanup.json --no-dry-run --quiet
rm -f /tmp/ar-cleanup.json
```

Build using **only `cloud/` as build context** (keeps VM scripts and tests out of the container):
```bash
gcloud builds submit cloud \
  --project="$PROJECT" \
  --region="$REGION" \
  --tag="${REGION}-docker.pkg.dev/${PROJECT}/${REPOSITORY}/${IMAGE_NAME}:${TAG}" \
  --quiet
```

## 7. Cloud Run: Controller First, Then Relay

Both services run the same container image (`gunicorn -b :8080 --threads 6 --timeout 45 app:app`, 1 worker process). Enable `--cpu-boost` on both for faster cold starts at no idle cost.

### 7.1 Deploy `hermes-control` (Private, Serialized)
```bash
gcloud run deploy hermes-control \
  --project="$PROJECT" --region="$REGION" \
  --image="${REGION}-docker.pkg.dev/${PROJECT}/${REPOSITORY}/${IMAGE_NAME}:${TAG}" \
  --service-account="hermes-control@${PROJECT}.iam.gserviceaccount.com" \
  --no-allow-unauthenticated \
  --ingress=all \
  --min-instances=0 \
  --max-instances=1 \
  --concurrency=1 \
  --cpu=1 --memory=256Mi --timeout=60 \
  --cpu-boost \
  --set-env-vars="MODE=control,PROJECT=${PROJECT},OWNER=${OWNER},ZONE=${ZONE},INSTANCE=${INSTANCE}" \
  --set-secrets="BOT_TOKEN=telegram-bot-token:latest" \
  --quiet
```

- `--max-instances=1 --concurrency=1` is mandatory: `cloud/app.py` protects `system/state` with a process-local `threading.Lock()`. Never split traffic across revisions.

Capture `CONTROL` (no trailing slash) and grant `roles/run.invoker`:
```bash
export CONTROL=$(gcloud run services describe hermes-control \
  --project="$PROJECT" --region="$REGION" --format='value(status.url)' | sed 's:/*$::')

for sa in hermes-relay hermes-scheduler hermes-vm; do
  gcloud run services add-iam-policy-binding hermes-control \
    --project="$PROJECT" --region="$REGION" \
    --member="serviceAccount:${sa}@${PROJECT}.iam.gserviceaccount.com" \
    --role="roles/run.invoker" --quiet
done
```

### 7.2 Deploy `hermes-relay` (Public Ingress)
```bash
gcloud run deploy hermes-relay \
  --project="$PROJECT" --region="$REGION" \
  --image="${REGION}-docker.pkg.dev/${PROJECT}/${REPOSITORY}/${IMAGE_NAME}:${TAG}" \
  --service-account="hermes-relay@${PROJECT}.iam.gserviceaccount.com" \
  --allow-unauthenticated \
  --ingress=all \
  --min-instances=0 \
  --max-instances=2 \
  --concurrency=80 \
  --cpu=1 --memory=256Mi --timeout=30 \
  --cpu-boost \
  --set-env-vars="MODE=relay,OWNER=${OWNER},CONTROL=${CONTROL},PHONE_SHA256=${PHONE_SHA256}" \
  --set-secrets="WEBHOOK_SECRET=telegram-webhook-secret:latest" \
  --quiet

export RELAY_HOST=$(gcloud run services describe hermes-relay \
  --project="$PROJECT" --region="$REGION" --format='value(status.url)' | sed 's:^https\?://::; s:/*$::')
```

- If adapting an existing system with custom Android header names, add `PHONE_KEY_HEADER=<name>,PHONE_EVENT_HEADER=<name>` to `--set-env-vars`.

## 8. Cloud Scheduler (`hermes-tick`)

```bash
gcloud scheduler jobs create http hermes-tick \
  --project="$PROJECT" --location="$REGION" \
  --schedule="* * * * *" \
  --uri="${CONTROL}/tick" \
  --http-method=POST \
  --oidc-service-account-email="hermes-scheduler@${PROJECT}.iam.gserviceaccount.com" \
  --oidc-token-audience="${CONTROL}" \
  --attempt-deadline=30s \
  --max-retry-attempts=0 \
  --quiet
```

- `--oidc-token-audience` must be the exact base `${CONTROL}` URL (no `/tick`, no trailing slash).

## 9. GCE Firewall, Debian 12 VM & Runtime Fuse

Restrict SSH to IAP (`35.235.240.0/20`). Non-Owner human operators also need `roles/iap.tunnelResourceAccessor`. Before removing any legacy public `0.0.0.0/0` TCP 22 rule (`default-allow-ssh`), verify IAP SSH works **and** confirm no other VM in the same VPC depends on it:

```bash
gcloud compute firewall-rules create allow-iap-ssh-hermes \
  --project="$PROJECT" --network=default \
  --direction=INGRESS --action=ALLOW --rules=tcp:22 \
  --source-ranges=35.235.240.0/20 --target-tags=hermes-vm --quiet
```

Create a lightweight **Debian 12** `e2-medium` (4 GB RAM, no `snapd` cold-boot penalty; ships `systemd-resolved` + `/run/systemd/resolve/stub-resolv.conf` on GCE):

```bash
gcloud compute instances create "$INSTANCE" \
  --project="$PROJECT" --zone="$ZONE" \
  --machine-type=e2-medium \
  --image-family=debian-12 --image-project=debian-cloud \
  --boot-disk-type=pd-standard --boot-disk-size=20GB \
  --service-account="hermes-vm@${PROJECT}.iam.gserviceaccount.com" \
  --scopes="https://www.googleapis.com/auth/userinfo.email" \
  --tags=hermes-vm \
  --shielded-secure-boot --shielded-vtpm --shielded-integrity-monitoring \
  --max-run-duration=21600s \
  --instance-termination-action=STOP \
  --no-restart-on-failure \
  --maintenance-policy=TERMINATE \
  --quiet
```

Bind `hermesVmPower` on the VM instance:
```bash
gcloud compute instances add-iam-policy-binding "$INSTANCE" \
  --project="$PROJECT" --zone="$ZONE" \
  --member="serviceAccount:hermes-control@${PROJECT}.iam.gserviceaccount.com" \
  --role="projects/${PROJECT}/roles/hermesVmPower" --quiet
```

**Updating `maxRunDuration` on an existing VM (no recreation needed):**
First send `/lock` in Telegram (or pause `hermes-tick`) so a wake/tick event cannot restart the VM mid-window. Wait until `status` is `TERMINATED`, run `set-scheduling`, then unlock/resume:
```bash
gcloud compute instances set-scheduling "$INSTANCE" \
  --project="$PROJECT" --zone="$ZONE" \
  --max-run-duration=21600s \
  --instance-termination-action=STOP \
  --no-restart-on-failure \
  --maintenance-policy=TERMINATE --quiet
```

- Note: `e2-medium` does **not** support GCE Suspend/Resume (`N1`/`N2`/`N2D` only).
- Note: `worker.py` fetches OIDC tokens from GCE metadata `/identity`, which works without `cloud-platform` OAuth scope.
