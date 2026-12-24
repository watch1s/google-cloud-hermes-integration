# Hermes Agent on Google Cloud

**English** · [Türkçe](README.tr.md) · [Setup](docs/setup.md) · [Android](docs/android.md) · [Operations](docs/operations.md) · [Field notes](docs/field-notes.md)

Open Hermes on Android to start a stopped 4 GB Compute Engine VM. Leave the app and a 60-second shutdown timer starts. If the agent is still working, the controller waits for it to finish. Telegram can wake the same machine while your phone is offline.

This setup runs on the **$10 monthly Google Cloud credit included with a Google AI Pro subscription**. The goal is to pay for VM time only when the assistant is actually needed, instead of leaving an idle server running overnight.

> [Google’s eligibility terms](https://support.google.com/googleone/answer/14534406?hl=en) require an active Google AI Pro membership linked to a Google Developer profile. The benefit comes through Google Developer Program Premium and does not extend to family members. Check your billing account before deploying. The credit is not a spending cap. Model access uses a separate account.

## Where this approach falls short

This setup is meant for occasional use. It has not been compared against an always-on VM over a full billing cycle, so which option costs less depends on your workload. Opening the app starts the VM even if you send nothing. Frequent short visits can mean repeated startup delays, and storage costs continue while the VM is stopped.

If you need an immediate reply or rely on jobs scheduled inside the VM, check those requirements first. A stopped VM cannot run its own scheduled jobs.

## What happened on a real phone?

In a live Android test starting from a fully stopped VM, opening Hermes, sending a message, receiving a reply, and returning to the home screen produced the timings below without any Telegram commands or manual macro runs:

| Milestone | Observed time |
|---|---:|
| Wake request → VM running | ~12 seconds |
| Leave the app → shutdown begins | ~60 seconds |
| Shutdown begins → VM stopped | ~47 seconds |

VM startup only measures Compute Engine. The gateway took about 80 seconds to become reachable in a separate cold start. Plan for a wait before sending the first message.

## How a stopped VM receives a wake request

The phone sends a small authenticated event to Cloud Run. Chat traffic uses a separate private Tailscale connection. Telegram messages can wait in Firestore until the VM comes online.

```mermaid
flowchart LR
    A[Android · MacroDroid] -->|open / close| R[Cloud Run relay]
    T[Telegram] -->|webhook| R
    R -->|IAM| C[Cloud Run controller]
    S[Cloud Scheduler] -->|tick| C
    C <--> F[(Firestore)]
    C -->|start / stop| V[Compute Engine VM]
    V -->|work status| C
    M[Hermes Mobile] <-->|Tailscale HTTPS| V
```

- **Built around a 150-hour monthly allowance:** Tight shutdown limits—the 60-second exit timer, the 30-minute mobile ceiling, and the 6-minute Telegram idle timeout—are intentional guardrails to stretch the $10 monthly credit and prevent forgotten idle VMs. You can adjust `LIMIT`, `IDLE`, `MOBILE_LIMIT`, and the 60-second exit delay in [cloud/policy.py](cloud/policy.py) for a different budget. Disk, networking and supporting services add costs outside this counter, and a full month’s bill has not been verified yet.
- **Return within 60 seconds** to cancel a pending shutdown.
- **Missed exit event?** The next safe idle check after 30 minutes from the last open can stop the VM, even if the app remains open. This fallback is covered by unit tests, though the full 30-minute wait was not run end-to-end on a live VM.
- **Telegram only?** The normal idle timeout is six minutes. The phone macros are optional.

## Try the shutdown policy locally

Run from the repository root with Python 3.12. No cloud credentials, dependencies or VM required.

```bash
python3 -m unittest -v test_policy
```

Read the [decision rules](cloud/policy.py), [tests](test_policy.py), [Cloud Run routes](cloud/app.py), and [VM delivery worker](worker.py). Full guides cover [setup](docs/setup.md), [Android automation](docs/android.md), [operations and Telegram commands](docs/operations.md), and [field notes](docs/field-notes.md). This repository is a reference implementation for a single owner and does not provision a Google Cloud project automatically.

## License

Released under the [MIT License](LICENSE).
