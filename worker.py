"""Forward ordered, authorized Telegram updates to loopback. No inbound VM port."""
import json
import os
from pathlib import Path
import sqlite3
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen

control = os.environ["CONTROL"]
secret = os.environ["WEBHOOK_SECRET"]
db = sqlite3.connect("/var/lib/hermes-delivery/events.sqlite")
db.execute("CREATE TABLE IF NOT EXISTS delivery(id INTEGER PRIMARY KEY, sent INTEGER)")
status = Path("/home/hermes/.hermes/gateway_state.json")
identity = "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/identity?"
expires = 0
ack = None
next_tick = 0


def busy():
    try:
        current = json.loads(status.read_text())
        return (current.get("gateway_state") != "running"
                or bool(current.get("active_agents", 1)) or bool(current.get("active_work")))
    except (OSError, ValueError):
        return True


while True:
    try:
        if time.time() >= expires:
            req = Request(identity + urlencode({"audience":control}),
                          headers={"Metadata-Flavor":"Google"})
            with urlopen(req, timeout=5) as result:
                token = result.read().decode().strip()
            expires = time.time() + 2700
        req = Request(control + "/pull", json.dumps({"ack":ack,"busy":busy()}).encode(),
                      {"Authorization":"Bearer "+token, "Content-Type":"application/json"})
        with urlopen(req,timeout=12) as result:
            item = json.load(result)
        ack = None
        if not item:
            if time.time() >= next_tick:
                next_tick = time.time() + 60
                tick = Request(control + "/tick", b"", {"Authorization":"Bearer "+token})
                with urlopen(tick, timeout=18) as response:
                    response.read()
            time.sleep(6)
            continue
        key = item["update_id"]
        if not db.execute("SELECT 1 FROM delivery WHERE id=?", (key,)).fetchone():
            req = Request("http://127.0.0.1:8443/telegram",json.dumps(item).encode(),
                          {"Content-Type":"application/json","X-Telegram-Bot-Api-Secret-Token":secret})
            with urlopen(req,timeout=8) as result:
                if result.status != 200:
                    raise RuntimeError()
            with db:
                db.execute("INSERT INTO delivery VALUES (?,?)",(key,int(time.time())))
                db.execute("DELETE FROM delivery WHERE sent<?",(int(time.time())-604800,))
            print("Telegram update accepted", flush=True)
        ack = key
    except Exception as exc:
        print("Delivery retry", type(exc).__name__, getattr(exc,"code",""), flush=True)
        time.sleep(10)
