# Field Notes: Waking Hermes from Android

[Overview](../README.md) · [Setup](setup.md) · [Android](android.md) · [Operations](operations.md) · [Türkçe](tr/deneyimler.md)

## 1 · Credit budget and VM sizing

The $10 monthly Google Cloud credit was earmarked for research, development work, and personal assistant tasks. A 1 GB instance left too little headroom for tooling, so a 4 GB VM started on demand was chosen instead. Model inference stays with the remote provider; the VM only runs Hermes, project tools, and connectors. The trade-off is waiting on cold starts.

## 2 · Early lessons from Telegram

Initial bring-up surfaced two distinct issues. A missing home channel warning was tied to where scheduled outputs should be routed. A `chatgpt.com:443` connection error pointed to DNS resolution inside the hardened unit: blocking gateway access to the GCP metadata IP (`169.254.169.254`) must not break local DNS, so the `systemd-resolved` stub file was bind-mounted read-only in [gateway.service](../gateway.service).

After a shutdown appeared stalled one night and the VM had to be stopped manually, shutdown tracking was split into three distinct states: stop requested, `STOPPING`, and Google-confirmed `TERMINATED`. Shutdown notifications now fire only after `TERMINATED` is confirmed, and the runtime counter stops extrapolating past a stop request.

## 3 · Why private mobile networking alone was not enough

Private HTTPS over Tailscale worked reliably once the VM was running, but on a stopped VM the mobile client stayed stuck on *Sending* because the VM endpoint cannot receive its own wake request while powered off. Separating power control into a lightweight authenticated `POST /wake` signal to Cloud Run solved this without putting any chat content on the public ingress path.

The initial design waited 6 minutes of idle time before shutting down. An unexpected early shutdown during testing turned out to come from a manual sleep command. Shutdown was then tightened to 60 seconds after leaving the app. A third macro sending periodic `present` heartbeats was also tested, but the final design runs with just two macros and ignores legacy `present` events. If a close event is missed, a 30-minute ceiling from the last `open` ensures the VM still stops at the next safe idle check—simply leaving the screen open does not extend runtime indefinitely.

## 4 · Catching the wrong MacroDroid trigger

During the first real phone test, the open request arrived and the message received a reply, yet returning to the home screen sent no second request and the sleep macro reported *Never run*. Inspecting the trigger before rotating keys revealed that `App Enabled/Disabled` had been picked instead of `Application Launched/Closed`. One successful launch did not prove the trigger type was right. After switching to `Application Launched/Closed`, the full test was repeated from a genuinely stopped VM.

## 5 · End-to-end live test

Cloud Run and Compute Engine logs were compared across a single Android test starting from a stopped, unlocked VM. After reading the reply in Hermes Mobile, the phone returned to the home screen.

| Milestone | Observed time |
|---|---:|
| Wake request → VM running | ~12 seconds |
| Home-screen exit signal → stop request | ~60 seconds |
| Stop request → VM fully stopped (`TERMINATED`) | ~47 seconds |

**Scope of evidence.** Canceling a pending shutdown by returning within 60 seconds was verified against the live service. The 30-minute fallback ceiling was covered by unit tests and observed in the live Firestore state counter, though a full 30-minute end-to-end wait was not run on the live VM. Long-running research tasks and a full month's final invoice were outside the scope of this single phone test.
