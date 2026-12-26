---
name: google-cloud-hermes-setup
description: Use when setting up, provisioning, migrating, or upgrading an on-demand Hermes Agent on Google Cloud with Cloud Run, Firestore, Compute Engine, Telegram webhooks, Tailscale, or Android MacroDroid triggers, especially on a constrained monthly cloud credit.
---

# Google Cloud Hermes Setup

## Overview

Provision or upgrade a single-owner, on-demand Hermes Agent stack on Google Cloud (`hermes-relay` + `hermes-control` on Cloud Run, Firestore, Cloud Scheduler, Debian 12 Compute Engine VM, Tailscale Serve, and Android MacroDroid) within a small monthly credit without breaking live deployments.

**REQUIRED SUB-SKILL:** Use `gcloud` for leaf-level flag validation, explicit `--project`/`--region`/`--zone`, and approval gates before billing, API, IAM, or destructive actions.

## Fresh Setup vs. Existing Upgrade

```dot
digraph setup_path {
    "Existing VM or Cloud Run?" [shape=diamond];
    "Audit units, ports & relay headers FIRST" [shape=box];
    "Run Phases 1-3" [shape=box];
    "Custom unit names or headers?" [shape=diamond];
    "Preserve names/headers; deploy control-only" [shape=box];
    "Safe in-place upgrade" [shape=box];

    "Existing VM or Cloud Run?" -> "Audit units, ports & relay headers FIRST" [label="yes"];
    "Existing VM or Cloud Run?" -> "Run Phases 1-3" [label="no"];
    "Audit units, ports & relay headers FIRST" -> "Custom unit names or headers?";
    "Custom unit names or headers?" -> "Preserve names/headers; deploy control-only" [label="yes"];
    "Custom unit names or headers?" -> "Safe in-place upgrade" [label="no"];
}
```

## Mandatory Invariants

| Area | Required Check / Value |
|---|---|
| Local tests | `python3 -m unittest discover -v -p "test_*.py"` passes before deploying |
| Billing disk quota | Audit `pd-standard` across **all projects on the billing account** (30 GB Always Free is billing-account-wide; disks cannot shrink) |
| Controller lock | `hermes-control`: `--max-instances=1`, `--concurrency=1`, `--no-allow-unauthenticated`, `--cpu-boost`, 100% traffic (never split) |
| Secrets | 3 separate secrets via `printf '%s'` (no trailing newline); `PHONE_SHA256` = SHA-256 of the **64-char ASCII hex text** |
| VM runtime fuse | `maxRunDuration` ≥ `21600s` (6h, `STOP`); patch stopped VMs via `set-scheduling` (`e2-medium` lacks Suspend/Resume) |
| Existing VM audit | Inspect `ls -la /etc/systemd/system/*.service`, user units, and `ss -tlnp \| grep -E '8443\|9120'` (never only `grep hermes`) |
| Telegram webhook | Set `allowed_updates: ["message", "callback_query"]`; confirm gateway does not overwrite it |

## Execution Phases

Load only the reference needed for the current phase:

1. **GCP Infrastructure & Cloud Run** — [references/gcp-provisioning.md](references/gcp-provisioning.md)
2. **VM, Telegram, Hardening & Tailscale** — [references/vm-telegram-tailscale.md](references/vm-telegram-tailscale.md)
3. **Android MacroDroid, Verification & Rollback** — [references/android-and-verification.md](references/android-and-verification.md)

## Red Flags — STOP

- Editing `/etc/fstab` (`noatime`) or running `compileall` as `root` in `/home/hermes` → **Forbidden.**
- Redeploying `hermes-relay` without verifying live `PHONE_KEY_HEADER`/`PHONE_EVENT_HEADER`, or using `--set-env-vars` on upgrades → **Breaks `/wake` (HTTP 403) or clobbers env vars; deploy `hermes-control` with `--image` only.**
- Running `install.sh` on a VM with custom service names → **Creates duplicate workers and port collisions.**
- Using `App Enabled/Disabled`, `App Activity Launched/Closed`, or a trigger `Device Unlocked` constraint in MacroDroid → **Use `Application Launched/Closed` + 2s wait + `If Screen Off -> Cancel`.**
- Static IPv4, Cloud NAT, VPC Connector, or `pd-ssd` on a $10 credit → **Drains budget while stopped.**
- Running `pair_telegram.py` / `check_telegram.py` on a live-webhook bot → **Breaks delivery.**

| Rationalization | Reality |
|---|---|
| "30 GB `pd-standard` is free" | Shared per **billing account**; another project consumes it, and disks cannot shrink. |
| "`*hermes*` units empty, safe to install" | Custom setups use non-`hermes` names; check all `/etc/systemd/system/*.service` and ports `8443`/`9120`. |
| "Redeploy both Cloud Run services" | Custom relay headers break immediately; audit live relay env/image first. |
| "`Device Unlocked` constraint works" | Android fires `Application Closed` before lock registers; use an in-action 2s wait + `Screen Off` check. |
