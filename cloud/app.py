import os
import time
from datetime import datetime, timezone
from uuid import uuid5, NAMESPACE_URL
from threading import Lock
from flask import Flask, abort, request, jsonify
from google.auth.transport.requests import AuthorizedSession, Request
from google.oauth2 import id_token
import google.auth
import requests
try:
    from cloud.policy import (
        command, decide, validate, valid_webhook_secret, valid_update,
        LIMIT, STAY_LIMIT, observe, heartbeat, valid_phone_key, mobile_event, clear_mobile,
    )
except ImportError:
    from policy import (
        command, decide, validate, valid_webhook_secret, valid_update,
        LIMIT, STAY_LIMIT, observe, heartbeat, valid_phone_key, mobile_event, clear_mobile,
    )

app = Flask(__name__, static_folder=None)
app.config["MAX_CONTENT_LENGTH"] = 65536
env = os.environ
owner = env["OWNER"]
lock = Lock()
if env["MODE"] == "relay":
    url = env["CONTROL"]
    cached = {}

    def get_token(force=False):
        with lock:
            if force or cached.get("until", 0) < time.time():
                cached.update(token=id_token.fetch_id_token(Request(), url), until=time.time()+2700)
            return cached["token"]

    def forward(path,body):
        token = get_token()
        resp = requests.post(url+path, json=body, timeout=20,
                             headers={"Authorization":"Bearer "+token})
        if resp.status_code == 401:
            token = get_token(force=True)
            resp = requests.post(url+path, json=body, timeout=20,
                                 headers={"Authorization":"Bearer "+token})
        return resp.content, resp.status_code, {"Content-Type":"application/json"}

    @app.post("/wake")
    def wake():
        key_header = env.get("PHONE_KEY_HEADER", "X-Hermes-Key")
        event_header = env.get("PHONE_EVENT_HEADER", "X-Hermes-Event")
        if not valid_phone_key(request.headers.get(key_header,""),env.get("PHONE_SHA256","")):
            abort(403)
        event = request.headers.get(event_header, "open")
        if event not in ("open", "close", "present"):
            abort(400)
        return forward("/phone-wake", {"event":event})

    @app.post("/telegram")
    def telegram():
        if not valid_webhook_secret(request.headers.get("X-Telegram-Bot-Api-Secret-Token",""),
                                    env["WEBHOOK_SECRET"]):
            return "", 403
        body = request.get_json(silent=True)
        if not valid_update(body, owner):
            return jsonify({}), 200
        return forward("/enqueue",body)
else:
    from google.cloud import firestore
    db = firestore.Client()
    auth = AuthorizedSession(google.auth.default()[0])
    zone = env.get("ZONE", "us-central1-a")
    instance = env.get("INSTANCE", "hermes-agent")
    endpoint = (f"https://compute.googleapis.com/compute/v1/projects/{env['PROJECT']}"
                f"/zones/{zone}/instances/{instance}")
    ref = db.document("system/state")
    jobs = db.collection("updates")

    def read():
        return ref.get().to_dict() or {}

    def refresh(s):
        r = auth.get(endpoint, timeout=5)
        r.raise_for_status()
        info = r.json()
        observe(s,info,int(time.time()))
        ref.set(s)
        return info

    def notify(s):
        if s.get("notify") and s["vm"]=="TERMINATED":
            text="Server stopped (confirmed by Google Cloud)."
            if s.get("locked"):
                text+=" Lock is active. Send /wake to start it again."
            try:
                r=requests.post("https://api.telegram.org/bot"+env["BOT_TOKEN"]+"/sendMessage",
                                json={"chat_id":int(owner),"text":text},timeout=5)
                if r.ok and r.json().get("ok"):
                    s["notify"]=False
                    ref.set(s)
                else:
                    print("Notification failed",r.status_code,flush=True)
            except Exception:
                print("Notification pending",flush=True)

    def power(s, now, info=None):
        if info is None:
            info=refresh(s)
        now=s["checked"]
        if s["vm"]=="TERMINATED" and s.get("notify"):
            notify(s)
        op=decide(s,s["vm"],now)
        if not op:
            if s["vm"]=="STOPPING" and s.get("sleep"):
                s["notify"]=True
                ref.set(s)
            return
        stamp=info.get("lastStartTimestamp" if op=="stop" else "lastStopTimestamp")
        key=str(uuid5(NAMESPACE_URL,endpoint+op+str(stamp)))
        res=auth.post(endpoint+"/"+op, params={"requestId":key},timeout=5)
        res.raise_for_status()
        if res.json().get("error"):
            raise RuntimeError("Compute operation failed")
        if op=="stop":
            s.update(vm="STOPPING",stop_retry=now+90,notify=True)
        else:
            s.update(vm="STARTING",retry=now+60,last=now,started=now,beat=0,busy=False)
        ref.set(s)

    def reply(text):
        return jsonify(method="sendMessage",chat_id=int(owner),text=text)

    def next_queued():
        return next(jobs.order_by("order").limit(1).stream(), None)

    @app.post("/phone-wake")
    def mobile():
        with lock:
            s=read()
            if s.get("locked"):
                return jsonify(status="locked"),423
            try:
                info=refresh(s)
                event = (request.get_json(silent=True) or {}).get("event", "open")
                result,code=mobile_event(s,s["checked"],event)
                if code in (200,202):
                    ref.set(s)
                if result=="queued":
                    power(s,s["checked"],info=info)
                return jsonify(status=result),code
            except Exception:
                return jsonify(status="check_failed"),503

    @app.post("/enqueue")
    def enqueue():
        data=request.get_json()
        if not validate(data, "internal", "internal", owner):
            abort(403)
        now=int(time.time())
        cmd=command(data)
        with lock:
            s=read()
            if cmd=="pair":
                return jsonify({})
            if cmd=="/status":
                try:
                    refresh(s)
                except Exception:
                    return reply("Could not verify Google Cloud status. Please try again later.")
                sec=int(s.get("used",0))
                mode="Locked" if s.get("locked") else "Unlocked"
                rem=int(s.get("stay_until",0))-s["checked"]
                stay=""
                if rem>0:
                    stay=f" · Stay {rem//3600}h{rem%3600//60:02}m" if rem>=3600 else f" · Stay {max(1,rem//60)}m"
                return reply(f"VM {s['vm']} · {mode}{stay} · Monthly estimate {sec//3600}:{sec//60%60:02}:{sec%60:02} / 150h · Pending {s.get('pending',0)}")
            job=jobs.document(str(data["update_id"]))
            if job.get().exists:
                return jsonify({})
            queued=cmd=="task"
            stopping=cmd in ("/lock","/sleep")
            if (queued or cmd=="/stay") and s.get("locked"):
                job.create({"at":now,"expires":datetime.fromtimestamp(now+604800,timezone.utc)})
                return reply("Locked. Request was not applied. Send /wake to unlock." if cmd=="/stay" else "Locked. Message was not queued. Send /wake to unlock.")
            if not stopping and s.get("used",0)>=LIMIT and s.get("month")==datetime.now(timezone.utc).strftime("%Y-%m"):
                return reply("Monthly runtime limit reached. Task was not queued.")
            if queued and s.get("pending",0)>=24:
                if next_queued() is not None:
                    return reply("Queue is full. Please try again later.")
                s["pending"]=0
            if stopping:
                if s.get("pending"):
                    if next_queued() is not None:
                        return reply("Pending work exists. Command was not applied.")
                    s["pending"]=0
                if cmd=="/lock":
                    s["locked"]=True
                clear_mobile(s)
                s.pop("stay_until",None)
                s.update(sleep=True,wake=False)
            else:
                if cmd=="/wake":
                    s["locked"]=False
                if cmd=="/stay":
                    clear_mobile(s)
                    s["stay_until"]=now+STAY_LIMIT
                else:
                    s.pop("close_at",None)
                s.update(last=now,wake=True,sleep=False)
            batch=db.batch()
            row={"at":now,"expires":datetime.fromtimestamp(now+604800,timezone.utc)}
            if queued:
                s["pending"]=s.get("pending",0)+1
                row.update(payload=data,order=data["update_id"])
            batch.create(job,row)
            batch.set(ref,s)
            batch.commit()
            if stopping or cmd in ("/wake","/stay") or s.get("vm")!="RUNNING":
                try:
                    power(s,now)
                except Exception:
                    return reply("Request saved, but the Google Cloud operation could not be verified. Check with /status.")
            if stopping:
                prefix="Locked. " if s.get("locked") else ""
                if s["vm"]=="TERMINATED":
                    return reply(prefix+"Server is already stopped.")
                if s["vm"]=="STOPPING":
                    return reply(prefix+"Stopping now. You will be notified once it halts.")
                return reply(prefix+"Shutdown queued. Checking active work and server status.")
            if cmd=="/stay":
                hours=STAY_LIMIT//3600
                if s["vm"]!="RUNNING":
                    return reply(f"Stay mode active for {hours}h. Starting the VM.")
                return reply(f"Stay mode active for {hours}h. Send /sleep when done.")
            if s["vm"]!="RUNNING":
                return reply("Request received. Starting the VM.")
            if cmd=="/wake":
                return reply("Lock cleared. Server is running.")
            return jsonify({})

    @app.post("/tick")
    def tick():
        with lock:
            s=read()
            power(s,int(time.time()))
            return jsonify(vm=s.get("vm"),pending=s.get("pending",0))

    @app.post("/pull")
    def pull():
        data=request.get_json(silent=True) or {}
        now=int(time.time())
        with lock:
            s=read()
            if s.get("vm") in ("STOPPING","TERMINATED"):
                return jsonify({})
            busy=bool(data.get("busy",True))
            heartbeat(s,busy,now)
            ack=data.get("ack")
            if type(ack) is int:
                doc=jobs.document(str(ack))
                row=doc.get().to_dict() or {}
                if "payload" in row:
                    s["pending"]=max(0,s.get("pending",0)-1)
                    s.update(last=now,result="Delivered to gateway")
                    batch=db.batch()
                    batch.update(doc,{"payload":firestore.DELETE_FIELD,"order":firestore.DELETE_FIELD})
                    batch.set(ref,s)
                    batch.commit()
            first=None
            if s.get("pending",0)>0:
                first=next_queued()
                if first is None:
                    s["pending"]=0
            s["wake"]=bool(s.get("pending")) and not s.get("locked")
            ref.set(s)
            # Also check at the live heartbeat cadence, not just the minute tick.
            if decide(s,"RUNNING",now) == "stop":
                power(s,now)
                return jsonify({})
            if s["wake"] and first is not None:
                return jsonify(first.to_dict()["payload"])
            return jsonify({})
