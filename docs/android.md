# Android Wake and Sleep Automation

[Overview](../README.md) · [Setup](setup.md) · [Operations](operations.md) · [Field notes](field-notes.md) · [Türkçe](tr/telefon.md)

Make sure Tailscale is connected on the phone, Hermes Mobile is paired over its private HTTPS URL, and MacroDroid is enabled. Verify that Hermes Mobile connects while the VM is running first, and keep its saved Direct URL unchanged.

## Two macros

In MacroDroid, go to **Add Macro → Triggers → Applications → Application Launched/Closed** and select **Hermes Agent** in both macros.

| Macro | Trigger | `X-Hermes-Event` |
|---|---|---|
| Hermes Wake | Application Launched | `open` (or omit the header) |
| Hermes Sleep | Application Closed | `close` |

In each macro, add **Actions → HTTP Request** using method **POST**, an empty body, and a 30-second timeout. Replace `<relay-host>` with your Cloud Run relay hostname:

```text
https://<relay-host>/wake
```

Under **Header Parameters**, add `X-Hermes-Key` to both macros with the raw 64-character hex mobile key from Secret Manager (without a `Bearer` prefix). In the sleep macro, add a second header `X-Hermes-Event` set to lowercase `close`. A missing event header defaults to `open`. Do not add a long delay on the phone—the controller owns the 15-minute shutdown timer (with a 10-minute Telegram warning). If you want locking the screen to keep the session alive without triggering `close`, insert a `Wait 2 seconds` action followed by an `If Screen Off -> Cancel Macro Actions` check before the HTTP POST (Android fires `Application Closed` slightly before `Device Locked` registers, so a trigger constraint alone misses the lock race). Never put the key in the URL, and never share screenshots or macro exports containing credentials.

**Menu pitfall.** `App Enabled/Disabled` tracks Android's package enabled state, not app launches. `App Activity Launched/Closed` asks for an explicit Android activity name—if you see **Enter Activity Name**, go back and pick **Application Launched/Closed** so the app list appears. Remove any old test triggers, grant Usage Access if prompted, and exclude MacroDroid from aggressive battery optimization so background triggers keep firing.

## Live phone test

1. Verify that the VM is `TERMINATED` in Google Cloud and unlocked (`/status` in Telegram). Keep Tailscale connected.
2. Tap Hermes Agent directly—do not send Telegram power commands or press **Test Actions** in MacroDroid. The relay logs should show the first `POST /wake` and Compute Engine should start the VM.
3. Once connected, send a short message. On a cold start, reaching the gateway can take around 80 seconds. If a message stays stuck on *Sending*, check session history before resending to avoid duplicate work.
4. After the reply arrives, return to the home screen. A second `POST /wake` should appear, followed by `close_at` in Firestore (`system/state`). Wait for `stop` and `TERMINATED` without reopening Hermes.
5. In a separate test, return to Hermes within 10 minutes and confirm that `close_at` is cleared silently without a warning notification. Leave the app again, confirm the Telegram warning arrives around minute 10 with `+30m` / `+1h` / `Stop Now` / `Lock` buttons, and verify that tapping `Stop Now` (or waiting to minute 15) stops the VM.

Manual **Test Actions** only verifies the HTTP request itself. Check both MacroDroid's last-run timestamp and Cloud Run logs together to confirm that the Android trigger actually fired.
