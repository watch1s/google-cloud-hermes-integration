# Hermes Agent on Google Cloud

**English** · [Türkçe](README.tr.md) · [Setup](docs/setup.md) · [Agent Skill](skills/google-cloud-hermes-setup/SKILL.md) · [Android](docs/android.md) · [Operations](docs/operations.md) · [Field notes](docs/field-notes.md)

Open Hermes on Android to start a stopped 4 GB Compute Engine VM. Leave the app and a 15-minute shutdown timer starts: if you do not return within 10 minutes, Telegram sends an interactive warning with `+30m` / `+1h` / `Stop Now` / `Lock` buttons. If the agent is still working, the controller waits and resets the timer once work completes. Telegram can also manage sessions anytime with `/status` or `/panel`.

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

- **Built around a 150-hour monthly allowance:** Guardrails—a 15-minute exit timer (`CLOSE_DELAY`) with a 10-minute Telegram warning (`WARN_BEFORE = 5m`), a 2-hour mobile ceiling (`MOBILE_LIMIT`) with a 30-minute active sliding extension (`ACTIVE_EXTEND`), a 4-hour `/stay` hold (`STAY_LIMIT`, extendable up to 6h via inline buttons), a 6-minute Telegram idle timeout (`IDLE`), and a 10-minute dead-worker fail-safe (`STALE_FORCE_STOP`)—protect the $10 monthly credit without cutting off active sessions. Adjust them in [cloud/policy.py](cloud/policy.py) for a different budget. Disk, networking and supporting services add costs outside this counter, and a full month’s bill has not been verified yet.
- **Return within 10 minutes** to cancel a pending shutdown silently without any notification.
- **Missed exit event?** The next safe idle check after 2 hours from the last open (or 30 minutes after the last active work past that ceiling) stops the VM.
- **Telegram only?** The normal idle timeout is six minutes, or send `/stay` (`/tut`) to hold the VM awake for 4 hours. The phone macros are optional.

## Try the shutdown policy locally

Run from the repository root with Python 3.12+. No cloud credentials, dependencies or VM required.

```bash
python3 -m unittest discover -v -p "test_*.py"
```

Read the [decision rules](cloud/policy.py), [tests](test_policy.py), [Cloud Run routes](cloud/app.py), and [VM delivery worker](worker.py). Full guides cover [setup](docs/setup.md), [Android automation](docs/android.md), [operations and Telegram commands](docs/operations.md), and [field notes](docs/field-notes.md). For AI coding agents (Antigravity, Claude Code, Codex, Gemini CLI), load the portable setup skill at [skills/google-cloud-hermes-setup/SKILL.md](skills/google-cloud-hermes-setup/SKILL.md) to provision or upgrade the stack from scratch with built-in budget and safety guardrails.

## License

Released under the [MIT License](LICENSE).
