"""Offline unit tests for worker.py."""
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from urllib.error import HTTPError

import worker


class _FakeUrlResponse:
    def __init__(self, body, status=200):
        self._body = body.encode() if isinstance(body, str) else body
        self.status = status

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.status_path = Path(self.tmp.name) / "gateway_state.json"
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.execute("CREATE TABLE IF NOT EXISTS delivery(id INTEGER PRIMARY KEY, sent INTEGER)")

    def test_is_busy_states(self):
        # Missing file -> busy
        self.assertTrue(worker.is_busy(self.status_path))
        # Invalid JSON -> busy
        self.status_path.write_text("{bad")
        self.assertTrue(worker.is_busy(self.status_path))
        # Gateway not running -> busy
        self.status_path.write_text(json.dumps({"gateway_state": "starting", "active_agents": 0, "active_work": False}))
        self.assertTrue(worker.is_busy(self.status_path))
        # Active agents -> busy
        self.status_path.write_text(json.dumps({"gateway_state": "running", "active_agents": 1, "active_work": False}))
        self.assertTrue(worker.is_busy(self.status_path))
        # Active work -> busy
        self.status_path.write_text(json.dumps({"gateway_state": "running", "active_agents": 0, "active_work": True}))
        self.assertTrue(worker.is_busy(self.status_path))
        # Idle -> not busy
        self.status_path.write_text(json.dumps({"gateway_state": "running", "active_agents": 0, "active_work": False}))
        self.assertFalse(worker.is_busy(self.status_path))

    def test_401_resets_token_expiry(self):
        self.status_path.write_text(json.dumps({"gateway_state": "running", "active_agents": 0, "active_work": False}))
        tokens = iter(["tok-1", "tok-2"])
        seen_auth = []
        now = [1000.0]

        def fake_open(req, timeout=5):
            if req.full_url.startswith(worker.IDENTITY_URL):
                return _FakeUrlResponse(next(tokens))
            seen_auth.append((req.full_url, req.get_header("Authorization")))
            if len(seen_auth) == 1:
                raise HTTPError(req.full_url, 401, "Unauthorized", {}, io.BytesIO(b""))
            return _FakeUrlResponse("{}")

        w = worker.DeliveryWorker(
            control="https://ctrl.example",
            secret="sec",
            db=self.db,
            status_path=self.status_path,
            opener=fake_open,
            clock=lambda: now[0],
            sleeper=lambda _: None,
        )
        # First call gets tok-1, hits 401 on /pull -> expires must be reset to 0!
        self.assertEqual(w.step(), "retry")
        self.assertEqual(w.expires, 0)

        # Next call (just 10s later, well before 2700s) MUST fetch tok-2 instead of reusing tok-1.
        now[0] += 10
        self.assertEqual(w.step(), "idle")
        self.assertEqual(seen_auth[0], ("https://ctrl.example/pull", "Bearer tok-1"))
        self.assertEqual(seen_auth[1], ("https://ctrl.example/pull", "Bearer tok-2"))

    def test_sqlite_dedup_and_ack(self):
        self.status_path.write_text(json.dumps({"gateway_state": "running", "active_agents": 0, "active_work": False}))
        payload = {"update_id": 42, "message": {"text": "hi"}}
        gateway_calls = []
        pull_payloads = [payload, payload]

        def fake_open(req, timeout=5):
            if req.full_url.startswith(worker.IDENTITY_URL):
                return _FakeUrlResponse("tok-1")
            if req.full_url.endswith("/pull"):
                return _FakeUrlResponse(json.dumps(pull_payloads.pop(0)))
            if req.full_url == "http://127.0.0.1:8443/telegram":
                gateway_calls.append(json.loads(req.data.decode()))
                return _FakeUrlResponse("{}", status=200)
            return _FakeUrlResponse("{}")

        w = worker.DeliveryWorker(
            control="https://ctrl.example",
            secret="sec",
            db=self.db,
            status_path=self.status_path,
            opener=fake_open,
            clock=lambda: 1000.0,
            sleeper=lambda _: None,
        )
        # First delivery forwards to gateway and records SQLite row + ack=42.
        self.assertEqual(w.step(), "delivered")
        self.assertEqual(w.ack, 42)
        self.assertEqual(len(gateway_calls), 1)
        # Duplicate delivery skips gateway POST but still sets ack=42.
        self.assertEqual(w.step(), "dedup")
        self.assertEqual(w.ack, 42)
        self.assertEqual(len(gateway_calls), 1)


if __name__ == "__main__":
    unittest.main()
