"""Forward ordered, authorized Telegram updates to loopback. No inbound VM port."""
import json
import os
from pathlib import Path
import sqlite3
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen

IDENTITY_URL = "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/identity?"
DEFAULT_DB = "/var/lib/hermes-delivery/events.sqlite"
DEFAULT_STATUS = Path("/home/hermes/.hermes/gateway_state.json")


def is_busy(status_path=DEFAULT_STATUS):
    try:
        current = json.loads(Path(status_path).read_text())
        return (current.get("gateway_state") != "running"
                or bool(current.get("active_agents", 1)) or bool(current.get("active_work")))
    except (OSError, ValueError):
        return True


class DeliveryWorker:
    def __init__(self, control, secret, db, status_path=DEFAULT_STATUS,
                 opener=urlopen, clock=time.time, sleeper=time.sleep):
        self.control = control
        self.secret = secret
        self.db = db
        self.status_path = Path(status_path)
        self.opener = opener
        self.clock = clock
        self.sleeper = sleeper
        self.token = ""
        self.expires = 0
        self.ack = None
        self.next_tick = 0

    def fetch_token(self):
        now = self.clock()
        if now >= self.expires or not self.token:
            req = Request(IDENTITY_URL + urlencode({"audience": self.control}),
                          headers={"Metadata-Flavor": "Google"})
            with self.opener(req, timeout=5) as result:
                self.token = result.read().decode().strip()
            self.expires = now + 2700
        return self.token

    def step(self):
        try:
            token = self.fetch_token()
            req = Request(self.control + "/pull",
                          json.dumps({"ack": self.ack, "busy": is_busy(self.status_path)}).encode(),
                          {"Authorization": "Bearer " + token, "Content-Type": "application/json"})
            with self.opener(req, timeout=12) as result:
                item = json.load(result)
            self.ack = None
            if not item:
                now = self.clock()
                if now >= self.next_tick:
                    self.next_tick = now + 60
                    tick = Request(self.control + "/tick", b"", {"Authorization": "Bearer " + token})
                    with self.opener(tick, timeout=18) as response:
                        response.read()
                self.sleeper(6)
                return "idle"
            key = item["update_id"]
            if not self.db.execute("SELECT 1 FROM delivery WHERE id=?", (key,)).fetchone():
                req = Request("http://127.0.0.1:8443/telegram", json.dumps(item).encode(),
                              {"Content-Type": "application/json", "X-Telegram-Bot-Api-Secret-Token": self.secret})
                with self.opener(req, timeout=8) as result:
                    if result.status != 200:
                        raise RuntimeError()
                now_int = int(self.clock())
                with self.db:
                    self.db.execute("INSERT INTO delivery VALUES (?,?)", (key, now_int))
                    self.db.execute("DELETE FROM delivery WHERE sent<?", (now_int - 604800,))
                print("Telegram update accepted", flush=True)
                self.ack = key
                return "delivered"
            self.ack = key
            return "dedup"
        except Exception as exc:
            code = getattr(exc, "code", "")
            if code == 401:
                self.expires = 0
            if hasattr(exc, "close"):
                exc.close()
            print("Delivery retry", type(exc).__name__, code, flush=True)
            self.sleeper(10)
            return "retry"


def main():
    db = sqlite3.connect(DEFAULT_DB)
    db.execute("CREATE TABLE IF NOT EXISTS delivery(id INTEGER PRIMARY KEY, sent INTEGER)")
    worker = DeliveryWorker(os.environ["CONTROL"], os.environ["WEBHOOK_SECRET"], db)
    while True:
        worker.step()


if __name__ == "__main__":
    main()
