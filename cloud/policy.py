"""Pure rules shared by ingress, controller and tests."""
import hmac
import re

LIMIT = 150 * 3600
IDLE = 360
MOBILE_LIMIT = 2 * 3600
ACTIVE_EXTEND = 30 * 60
CLOSE_DELAY = 15 * 60
WARN_BEFORE = 5 * 60
STAY_LIMIT = 4 * 3600
MAX_EXTEND = 6 * 3600
BEAT_FRESH = 100
STALE_FORCE_STOP = 600
COMMANDS = {
    "/status": "/status",
    "/panel": "/status",
    "/wake": "/wake",
    "/sleep": "/sleep",
    "/lock": "/lock",
    "/stay": "/stay",
    "/durum": "/status",
    "/uyandir": "/wake",
    "/uyut": "/sleep",
    "/kilitle": "/lock",
    "/tut": "/stay",
}
CALLBACKS = {
    "ctrl:ext30": "cb:ext30",
    "ctrl:ext60": "cb:ext60",
    "ctrl:sleep": "cb:sleep",
    "ctrl:lock": "cb:lock",
    "ctrl:wake": "cb:wake",
    "ctrl:status": "cb:status",
}


def valid_webhook_secret(supplied, expected):
    return bool(expected) and hmac.compare_digest(supplied.encode(), expected.encode())


def valid_update(data, owner):
    if not isinstance(data, dict) or type(data.get("update_id")) is not int:
        return False
    callback = data.get("callback_query")
    if callback is not None and ("message" in data or not isinstance(callback, dict)):
        return False
    item = callback if callback is not None else data
    msg = item.get("message")
    if not isinstance(msg, dict):
        return False
    user = (callback if callback is not None else msg).get("from")
    chat = msg.get("chat")
    return (isinstance(user, dict) and isinstance(chat, dict)
            and user.get("is_bot") is False and chat.get("type") == "private"
            and type(user.get("id")) is int and type(chat.get("id")) is int
            and user["id"] == chat["id"] == int(owner)
            and (isinstance(callback.get("data"), str) if callback is not None
                 else isinstance(msg.get("text"), str)))


def validate(data, supplied, expected, owner):
    return valid_webhook_secret(supplied, expected) and valid_update(data, owner)


def command(data):
    callback = data.get("callback_query")
    if isinstance(callback, dict):
        cb_data = callback.get("data", "")
        if cb_data in CALLBACKS:
            return CALLBACKS[cb_data]
        return "task"
    text = data.get("message", {}).get("text", "")
    if re.fullmatch(r"/start [0-9a-f]{24}", text):
        return "pair"
    return COMMANDS.get(text, "task")


def active_deadline(state):
    if state.get("stay_until", 0) > 0:
        return "stay", state["stay_until"]
    if state.get("close_at", 0) > 0:
        return "close", state["close_at"]
    if state.get("foreground_until", 0) > 0:
        return "mobile", state["foreground_until"]
    return None


def should_warn(state, vm, now):
    if vm != "RUNNING":
        return None
    if state.get("sleep") or state.get("locked") or state.get("pending") or state.get("busy"):
        return None
    beat = state.get("beat", 0)
    if beat <= 0 or now - beat > BEAT_FRESH:
        return None
    active = active_deadline(state)
    if not active:
        return None
    reason, deadline = active
    rem = deadline - now
    if 0 < rem <= WARN_BEFORE and state.get("warned_until") != deadline:
        return reason, deadline
    return None


def extend_session(state, now, seconds):
    if state.get("close_at"):
        base = now
    else:
        base = max(now, state.get("stay_until", 0), state.get("foreground_until", 0))
    new_until = min(now + MAX_EXTEND, base + seconds)
    clear_mobile(state)
    state["stay_until"] = new_until
    state.pop("warned_until", None)
    state.pop("warn_retry", None)
    state.update(last=now, wake=True, sleep=False)
    return new_until


def decide(state, vm, now):
    if vm == "TERMINATED":
        if not state.get("locked") and state.get("wake") and state.get("used", 0) < LIMIT and now >= state.get("retry", 0):
            return "start"
    if vm == "RUNNING" and (state.get("locked") or not state.get("wake")):
        if state.get("pending") or now < state.get("stop_retry",0):
            return None
        beat = state.get("beat", 0)
        fresh = beat > 0 and now - beat <= BEAT_FRESH
        if fresh:
            if state.get("busy"):
                return None
        else:
            alive_at = max(beat, state.get("started", 0))
            if not alive_at or now - alive_at < STALE_FORCE_STOP:
                return None
        deadline = state.get("close_at") or state.get("foreground_until")
        idle = (now >= deadline if deadline else
                now - state.get("last", now) >= IDLE)
        stay_active = fresh and now < state.get("stay_until", 0)
        if state.get("sleep") or state.get("used", 0) >= LIMIT:
            return "stop"
        if not stay_active and idle:
            return "stop"
    return None


def observe(s, info, now):
    """Count observed running time only, never extrapolate past a stop request."""
    from datetime import datetime, timezone
    dt = datetime.fromtimestamp(now, timezone.utc)
    month = dt.strftime("%Y-%m")
    if s.get("month") != month:
        s.update(month=month, used=0)
    start = int(datetime.fromisoformat(info["lastStartTimestamp"]).timestamp()) if info.get("lastStartTimestamp") else now
    boundary = int(dt.replace(day=1,hour=0,minute=0,second=0).timestamp())
    vm = info["status"]
    if vm == "RUNNING":
        s["started"] = start
        since = max(start, boundary, s.get("checked",now))
        if s.get("vm") != "STOPPING" or now >= s.get("stop_retry",0):
            s["used"] = s.get("used",0) + max(0,now-since)
    if vm == "TERMINATED":
        s.update(beat=0,busy=False,sleep=False,stop_retry=0,started=0)
        if not s.get("wake"):
            clear_mobile(s)
            s.pop("stay_until", None)
    s.update(vm=vm,checked=now)
    if s.get("locked"):
        s["wake"]=False


def heartbeat(s, busy, now):
    # Begin the full idle interval on the first confirmed idle sample.
    if busy or s.get("busy") or s.get("vm") != "RUNNING":
        s["last"] = now
        if s.get("foreground_until"):
            s["foreground_until"] = max(s["foreground_until"], now + ACTIVE_EXTEND)
        if s.get("close_at"):
            s["close_at"] = max(s["close_at"], now + CLOSE_DELAY)
    s.update(beat=now, busy=busy, vm="RUNNING")


def valid_phone_key(value, digest):
    import hashlib
    return (len(value)==64 and len(digest)==64 and digest.isascii()
            and hmac.compare_digest(hashlib.sha256(value.encode()).hexdigest(),digest))


def clear_mobile(s):
    s.pop("close_at", None)
    s.pop("foreground_until", None)
    s.pop("warned_until", None)
    s.pop("warn_retry", None)


def mobile_event(s, now, event):
    if event == "open":
        result, code = phone_wake(s, now)
        if code in (200, 202):
            clear_mobile(s)
            s["foreground_until"] = now + MOBILE_LIMIT
        return result, code
    if event == "present":
        return "ignored", 200
    if event != "close":
        return "invalid", 400
    if s.get("locked"):
        return "locked", 423
    if now < s.get("stay_until", 0):
        clear_mobile(s)
        return "stay_active", 200
    if not s.get("foreground_until"):
        return "ignored", 200
    clear_mobile(s)
    s["close_at"] = now + CLOSE_DELAY
    return "scheduled", 202


def phone_wake(s, now):
    if s.get("locked"):
        return "locked", 423
    if s.get("used",0) >= LIMIT:
        return "monthly_limit", 429
    if s.get("sleep") and s.get("vm")=="RUNNING":
        return "sleep_requested", 409
    if s.get("vm")=="RUNNING":
        return "running", 200
    if s.get("vm") in ("PROVISIONING","STAGING","STARTING","REPAIRING") or s.get("wake"):
        return "starting", 202
    if s.get("vm") not in ("TERMINATED","STOPPING"):
        return "unavailable", 409
    s.update(wake=True, last=now, sleep=False)
    return "queued", 202
