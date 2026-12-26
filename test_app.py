"""Offline unit tests for cloud/app.py using lightweight stdlib stubs."""
import importlib
import os
import sys
import types
import unittest
from unittest.mock import patch


class _AbortError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


class _FakeRequest:
    def __init__(self):
        self.headers = {}
        self._json = None

    def set(self, body=None, headers=None):
        self._json = body
        self.headers = headers or {}

    def get_json(self, silent=False):
        return self._json


class _FakeFlask:
    def __init__(self, name, static_folder=None):
        self.name = name
        self.config = {}
        self.routes = {}

    def post(self, path):
        def decorator(fn):
            self.routes[path] = fn
            return fn
        return decorator


_DELETE = object()


class _FakeSnapshot:
    def __init__(self, data):
        self._data = dict(data) if data is not None else None
        self.exists = data is not None

    def to_dict(self):
        return dict(self._data) if self._data is not None else None


class _FakeDocRef:
    def __init__(self, store, path):
        self._store = store
        self._path = path

    def get(self):
        return _FakeSnapshot(self._store.get(self._path))

    def set(self, data):
        self._store[self._path] = dict(data)

    def create(self, data):
        if self._path in self._store:
            raise RuntimeError("already exists")
        self._store[self._path] = dict(data)

    def update(self, fields):
        doc = self._store.setdefault(self._path, {})
        for key, value in fields.items():
            if value is _DELETE:
                doc.pop(key, None)
            else:
                doc[key] = value


class _FakeQuery:
    def __init__(self, store, prefix, field, count=None):
        self._store = store
        self._prefix = prefix
        self._field = field
        self._count = count

    def limit(self, count):
        return _FakeQuery(self._store, self._prefix, self._field, count)

    def stream(self):
        rows = [
            data for path, data in self._store.items()
            if path.startswith(self._prefix) and self._field in data
        ]
        rows.sort(key=lambda row: row[self._field])
        if self._count is not None:
            rows = rows[: self._count]
        return iter([_FakeSnapshot(row) for row in rows])


class _FakeCollection:
    def __init__(self, store, name):
        self._store = store
        self._name = name

    def document(self, doc_id):
        return _FakeDocRef(self._store, f"{self._name}/{doc_id}")

    def order_by(self, field):
        return _FakeQuery(self._store, f"{self._name}/", field)


class _FakeBatch:
    def __init__(self):
        self._ops = []

    def create(self, doc_ref, data):
        self._ops.append(("create", doc_ref, dict(data)))

    def set(self, doc_ref, data):
        self._ops.append(("set", doc_ref, dict(data)))

    def update(self, doc_ref, fields):
        self._ops.append(("update", doc_ref, dict(fields)))

    def commit(self):
        for op, doc_ref, payload in self._ops:
            getattr(doc_ref, op)(payload)


class _FakeFirestoreClient:
    def __init__(self, store):
        self._store = store

    def document(self, path):
        return _FakeDocRef(self._store, path)

    def collection(self, name):
        return _FakeCollection(self._store, name)

    def batch(self):
        return _FakeBatch()


class _FakeHttpResponse:
    def __init__(self, status_code=200, payload=None, content=b"{}"):
        self.status_code = status_code
        self.ok = 200 <= status_code < 300
        self._payload = {} if payload is None else payload
        self.content = content

    def json(self):
        return dict(self._payload)

    def raise_for_status(self):
        if not self.ok:
            raise RuntimeError(f"HTTP {self.status_code}")


class _FakeAuthSession:
    def __init__(self, get_responses=None, post_responses=None):
        self.get_calls = []
        self.post_calls = []
        self._get_responses = list(get_responses or [])
        self._post_responses = list(post_responses or [])

    def get(self, url, timeout=5):
        self.get_calls.append(url)
        return self._get_responses.pop(0) if self._get_responses else _FakeHttpResponse(200, {"status": "TERMINATED"})

    def post(self, url, params=None, timeout=5):
        self.post_calls.append((url, params))
        return self._post_responses.pop(0) if self._post_responses else _FakeHttpResponse(200, {})


def _load_app(env_vars, store=None, auth_session=None, requests_post=None, token_fetcher=None):
    fake_request = _FakeRequest()
    fake_store = {} if store is None else store
    fake_session = auth_session or _FakeAuthSession()

    flask_mod = types.ModuleType("flask")
    flask_mod.Flask = _FakeFlask
    flask_mod.request = fake_request
    flask_mod.abort = lambda code: (_ for _ in ()).throw(_AbortError(code))
    flask_mod.jsonify = lambda *args, **kwargs: args[0] if args else dict(kwargs)

    google_mod = types.ModuleType("google")
    auth_mod = types.ModuleType("google.auth")
    auth_mod.default = lambda: (object(), "test-project")
    transport_mod = types.ModuleType("google.auth.transport")
    auth_req_mod = types.ModuleType("google.auth.transport.requests")
    auth_req_mod.AuthorizedSession = lambda creds: fake_session
    auth_req_mod.Request = lambda: object()
    transport_mod.requests = auth_req_mod
    auth_mod.transport = transport_mod
    google_mod.auth = auth_mod

    oauth2_mod = types.ModuleType("google.oauth2")
    id_token_mod = types.ModuleType("google.oauth2.id_token")
    id_token_mod.fetch_id_token = token_fetcher or (lambda req, aud: "tok-1")
    oauth2_mod.id_token = id_token_mod
    google_mod.oauth2 = oauth2_mod

    cloud_mod = types.ModuleType("google.cloud")
    firestore_mod = types.ModuleType("google.cloud.firestore")
    firestore_mod.DELETE_FIELD = _DELETE
    firestore_mod.Client = lambda: _FakeFirestoreClient(fake_store)
    cloud_mod.firestore = firestore_mod
    google_mod.cloud = cloud_mod

    requests_mod = types.ModuleType("requests")
    requests_mod.post = requests_post or (lambda *a, **kw: _FakeHttpResponse(200, {}, b"{}"))

    stubs = {
        "flask": flask_mod,
        "google": google_mod,
        "google.auth": auth_mod,
        "google.auth.transport": transport_mod,
        "google.auth.transport.requests": auth_req_mod,
        "google.oauth2": oauth2_mod,
        "google.oauth2.id_token": id_token_mod,
        "google.cloud": cloud_mod,
        "google.cloud.firestore": firestore_mod,
        "requests": requests_mod,
    }
    sys.modules.pop("cloud.app", None)
    with patch.dict(sys.modules, stubs), patch.dict(os.environ, env_vars, clear=True):
        module = importlib.import_module("cloud.app")
    module.env = dict(env_vars)
    return module, fake_request, fake_store, fake_session


class AppTests(unittest.TestCase):
    def test_relay_telegram_403_on_bad_secret_200_on_ignored_update(self):
        forwarded = []

        def fake_post(url, json=None, timeout=20, headers=None):
            forwarded.append((url, json, headers))
            return _FakeHttpResponse(200, {}, b'{"ok":true}')

        mod, req, _, _ = _load_app(
            {
                "MODE": "relay",
                "OWNER": "5",
                "CONTROL": "https://ctrl.example",
                "WEBHOOK_SECRET": "sec",
                "PHONE_SHA256": "0" * 64,
            },
            requests_post=fake_post,
        )
        handler = mod.app.routes["/telegram"]

        # Wrong secret -> 403
        req.set({"update_id": 1}, {"X-Telegram-Bot-Api-Secret-Token": "wrong"})
        self.assertEqual(handler(), ("", 403))
        self.assertEqual(len(forwarded), 0)

        # Valid secret + non-text (photo) update -> 200 {} (no Telegram retry storm)
        req.set(
            {
                "update_id": 2,
                "message": {
                    "from": {"id": 5, "is_bot": False},
                    "chat": {"type": "private", "id": 5},
                    "photo": [{"file_id": "p1"}],
                },
            },
            {"X-Telegram-Bot-Api-Secret-Token": "sec"},
        )
        self.assertEqual(handler(), ({}, 200))
        self.assertEqual(len(forwarded), 0)

        # Valid secret + non-owner message -> 200 {}
        req.set(
            {
                "update_id": 3,
                "message": {
                    "from": {"id": 999, "is_bot": False},
                    "chat": {"type": "private", "id": 999},
                    "text": "hi",
                },
            },
            {"X-Telegram-Bot-Api-Secret-Token": "sec"},
        )
        self.assertEqual(handler(), ({}, 200))
        self.assertEqual(len(forwarded), 0)

        # Valid secret + valid owner text -> forwarded
        valid_body = {
            "update_id": 4,
            "message": {
                "from": {"id": 5, "is_bot": False},
                "chat": {"type": "private", "id": 5},
                "text": "hello",
            },
        }
        req.set(valid_body, {"X-Telegram-Bot-Api-Secret-Token": "sec"})
        body, status, _ = handler()
        self.assertEqual(status, 200)
        self.assertEqual(body, b'{"ok":true}')
        self.assertEqual(len(forwarded), 1)
        self.assertEqual(forwarded[0][0], "https://ctrl.example/enqueue")

    def test_relay_forward_retries_once_on_401_with_fresh_token(self):
        tokens = iter(["tok-stale", "tok-fresh"])
        calls = []

        def fake_post(url, json=None, timeout=20, headers=None):
            calls.append(headers["Authorization"])
            if len(calls) == 1:
                return _FakeHttpResponse(401, {}, b"unauthorized")
            return _FakeHttpResponse(200, {}, b'{"ok":true}')

        mod, _, _, _ = _load_app(
            {
                "MODE": "relay",
                "OWNER": "5",
                "CONTROL": "https://ctrl.example",
                "WEBHOOK_SECRET": "sec",
                "PHONE_SHA256": "0" * 64,
            },
            requests_post=fake_post,
            token_fetcher=lambda req, aud: next(tokens),
        )
        content, status, _ = mod.forward("/phone-wake", {"event": "open"})
        self.assertEqual(status, 200)
        self.assertEqual(content, b'{"ok":true}')
        self.assertEqual(calls, ["Bearer tok-stale", "Bearer tok-fresh"])

    def test_relay_wake_supports_custom_header_names(self):
        import hashlib
        key = "a" * 64
        digest = hashlib.sha256(key.encode()).hexdigest()
        forwarded = []

        def fake_post(url, json=None, timeout=20, headers=None):
            forwarded.append((url, json))
            return _FakeHttpResponse(202, {}, b'{"status":"queued"}')

        mod, req, _, _ = _load_app(
            {
                "MODE": "relay",
                "OWNER": "5",
                "CONTROL": "https://ctrl.example",
                "WEBHOOK_SECRET": "sec",
                "PHONE_SHA256": digest,
                "PHONE_KEY_HEADER": "X-Custom-Key",
                "PHONE_EVENT_HEADER": "X-Custom-Event",
            },
            requests_post=fake_post,
        )
        req.set(None, {"X-Custom-Key": key, "X-Custom-Event": "close"})
        body, status, _ = mod.app.routes["/wake"]()
        self.assertEqual(status, 202)
        self.assertEqual(forwarded, [("https://ctrl.example/phone-wake", {"event": "close"})])

    def test_control_uses_zone_and_instance_env_vars(self):
        default_mod, _, _, _ = _load_app(
            {"MODE": "control", "PROJECT": "p1", "OWNER": "5", "BOT_TOKEN": "t"}
        )
        self.assertEqual(
            default_mod.endpoint,
            "https://compute.googleapis.com/compute/v1/projects/p1/zones/us-central1-a/instances/hermes-agent",
        )
        custom_mod, _, _, _ = _load_app(
            {
                "MODE": "control",
                "PROJECT": "p2",
                "ZONE": "europe-west1-b",
                "INSTANCE": "hermes-eu",
                "OWNER": "5",
                "BOT_TOKEN": "t",
            }
        )
        self.assertEqual(
            custom_mod.endpoint,
            "https://compute.googleapis.com/compute/v1/projects/p2/zones/europe-west1-b/instances/hermes-eu",
        )

    def test_control_phone_wake_refreshes_gce_only_once(self):
        session = _FakeAuthSession(
            get_responses=[
                _FakeHttpResponse(
                    200,
                    {"status": "TERMINATED", "lastStopTimestamp": "2026-01-01T00:00:00+00:00"},
                )
            ],
            post_responses=[_FakeHttpResponse(200, {})],
        )
        mod, req, store, _ = _load_app(
            {"MODE": "control", "PROJECT": "p1", "OWNER": "5", "BOT_TOKEN": "t"},
            auth_session=session,
        )
        req.set({"event": "open"})
        body, status = mod.app.routes["/phone-wake"]()
        self.assertEqual((body, status), ({"status": "queued"}, 202))
        self.assertEqual(len(session.get_calls), 1)
        self.assertEqual(len(session.post_calls), 1)
        self.assertTrue(session.post_calls[0][0].endswith("/start"))
        self.assertGreater(store["system/state"].get("started", 0), 0)

    def test_control_pull_reconciles_drifted_pending_and_stops(self):
        store = {
            "system/state": {
                "vm": "RUNNING",
                "pending": 2,
                "wake": True,
                "last": 100,
                "beat": 590,
                "busy": False,
                "checked": 590,
                "month": "1970-01",
                "used": 0,
            }
        }
        session = _FakeAuthSession(
            get_responses=[
                _FakeHttpResponse(
                    200,
                    {"status": "RUNNING", "lastStartTimestamp": "1970-01-01T00:01:00+00:00"},
                )
            ],
            post_responses=[_FakeHttpResponse(200, {})],
        )
        mod, req, _, _ = _load_app(
            {"MODE": "control", "PROJECT": "p1", "OWNER": "5", "BOT_TOKEN": "t"},
            store=store,
            auth_session=session,
        )
        req.set({"busy": False})
        with patch.object(mod.time, "time", return_value=600):
            result = mod.app.routes["/pull"]()
        self.assertEqual(result, {})
        self.assertEqual(store["system/state"]["pending"], 0)
        self.assertFalse(store["system/state"]["wake"])
        self.assertEqual(len(session.post_calls), 1)
        self.assertTrue(session.post_calls[0][0].endswith("/stop"))

    def test_control_sleep_and_lock_reconcile_drifted_pending(self):
        store = {
            "system/state": {
                "vm": "TERMINATED",
                "pending": 3,
                "wake": True,
            }
        }
        session = _FakeAuthSession(
            get_responses=[_FakeHttpResponse(200, {"status": "TERMINATED"})],
        )
        mod, req, _, _ = _load_app(
            {"MODE": "control", "PROJECT": "p1", "OWNER": "5", "BOT_TOKEN": "t"},
            store=store,
            auth_session=session,
        )
        req.set(
            {
                "update_id": 10,
                "message": {
                    "from": {"id": 5, "is_bot": False},
                    "chat": {"type": "private", "id": 5},
                    "text": "/lock",
                },
            }
        )
        result = mod.app.routes["/enqueue"]()
        self.assertEqual(store["system/state"]["pending"], 0)
        self.assertTrue(store["system/state"]["locked"])
        self.assertIn("Locked.", result["text"])

    def test_control_queue_full_reconciles_when_empty(self):
        store = {
            "system/state": {
                "vm": "TERMINATED",
                "pending": 24,
                "wake": False,
            }
        }
        session = _FakeAuthSession(
            get_responses=[_FakeHttpResponse(200, {"status": "TERMINATED"})],
            post_responses=[_FakeHttpResponse(200, {})],
        )
        mod, req, _, _ = _load_app(
            {"MODE": "control", "PROJECT": "p1", "OWNER": "5", "BOT_TOKEN": "t"},
            store=store,
            auth_session=session,
        )
        req.set(
            {
                "update_id": 11,
                "message": {
                    "from": {"id": 5, "is_bot": False},
                    "chat": {"type": "private", "id": 5},
                    "text": "new task",
                },
            }
        )
        result = mod.app.routes["/enqueue"]()
        self.assertEqual(store["system/state"]["pending"], 1)
        self.assertIn("Starting the VM.", result["text"])

    def test_control_stay_on_terminated_vm_preserves_stay_until_and_starts(self):
        store = {
            "system/state": {
                "vm": "TERMINATED",
                "foreground_until": 500,
                "close_at": 600,
            }
        }
        session = _FakeAuthSession(
            get_responses=[_FakeHttpResponse(200, {"status": "TERMINATED"})],
            post_responses=[_FakeHttpResponse(200, {})],
        )
        mod, req, _, _ = _load_app(
            {"MODE": "control", "PROJECT": "p1", "OWNER": "5", "BOT_TOKEN": "t"},
            store=store,
            auth_session=session,
        )
        req.set(
            {
                "update_id": 20,
                "message": {
                    "from": {"id": 5, "is_bot": False},
                    "chat": {"type": "private", "id": 5},
                    "text": "/tut",
                },
            }
        )
        with patch.object(mod.time, "time", return_value=1000):
            result = mod.app.routes["/enqueue"]()
        state = store["system/state"]
        self.assertEqual(state["stay_until"], 15400)
        self.assertNotIn("foreground_until", state)
        self.assertNotIn("close_at", state)
        self.assertEqual(len(session.post_calls), 1)
        self.assertTrue(session.post_calls[0][0].endswith("/start"))
        self.assertIn("Stay mode active for 4h", result["text"])
        self.assertIn("Starting the VM.", result["text"])

    def test_control_stay_rejected_when_locked_and_deduped(self):
        store = {"system/state": {"vm": "TERMINATED", "locked": True}}
        mod, req, _, _ = _load_app(
            {"MODE": "control", "PROJECT": "p1", "OWNER": "5", "BOT_TOKEN": "t"},
            store=store,
        )
        req.set(
            {
                "update_id": 21,
                "message": {
                    "from": {"id": 5, "is_bot": False},
                    "chat": {"type": "private", "id": 5},
                    "text": "/stay",
                },
            }
        )
        result = mod.app.routes["/enqueue"]()
        self.assertIn("Locked.", result["text"])
        self.assertIn("updates/21", store)
        self.assertNotIn("stay_until", store["system/state"])

    def test_control_status_formats_stay_remaining_hours_and_minutes(self):
        # >= 1 hour -> 3h45m
        store_h = {"system/state": {"vm": "RUNNING", "stay_until": 14500, "used": 0, "month": "1970-01"}}
        session_h = _FakeAuthSession(
            get_responses=[_FakeHttpResponse(200, {"status": "RUNNING", "lastStartTimestamp": "1970-01-01T00:00:00+00:00"})]
        )
        mod_h, req_h, _, _ = _load_app(
            {"MODE": "control", "PROJECT": "p1", "OWNER": "5", "BOT_TOKEN": "t"},
            store=store_h,
            auth_session=session_h,
        )
        req_h.set(
            {
                "update_id": 22,
                "message": {
                    "from": {"id": 5, "is_bot": False},
                    "chat": {"type": "private", "id": 5},
                    "text": "/status",
                },
            }
        )
        with patch.object(mod_h.time, "time", return_value=1000):
            res_h = mod_h.app.routes["/enqueue"]()
        self.assertIn("Stay 3h45m", res_h["text"])

        # < 1 hour -> 45m
        store_m = {"system/state": {"vm": "RUNNING", "stay_until": 3700, "used": 0, "month": "1970-01"}}
        session_m = _FakeAuthSession(
            get_responses=[_FakeHttpResponse(200, {"status": "RUNNING", "lastStartTimestamp": "1970-01-01T00:00:00+00:00"})]
        )
        mod_m, req_m, _, _ = _load_app(
            {"MODE": "control", "PROJECT": "p1", "OWNER": "5", "BOT_TOKEN": "t"},
            store=store_m,
            auth_session=session_m,
        )
        req_m.set(
            {
                "update_id": 23,
                "message": {
                    "from": {"id": 5, "is_bot": False},
                    "chat": {"type": "private", "id": 5},
                    "text": "/status",
                },
            }
        )
        with patch.object(mod_m.time, "time", return_value=1000):
            res_m = mod_m.app.routes["/enqueue"]()
        self.assertIn("Stay 45m", res_m["text"])
        self.assertIn("inline_keyboard", res_m["reply_markup"])

    def test_control_pull_sends_warning_once_at_10m_with_buttons(self):
        sent = []

        def fake_post(url, json=None, timeout=5, headers=None):
            sent.append((url, json))
            return _FakeHttpResponse(200, {"ok": True}, b'{"ok":true}')

        store = {
            "system/state": {
                "vm": "RUNNING",
                "close_at": 1900,
                "last": 1000,
                "beat": 1595,
                "busy": False,
                "checked": 1595,
                "month": "1970-01",
                "used": 0,
            }
        }
        mod, req, _, _ = _load_app(
            {"MODE": "control", "PROJECT": "p1", "OWNER": "5", "BOT_TOKEN": "tok"},
            store=store,
            requests_post=fake_post,
        )
        req.set({"busy": False})
        # At t=1600 (10m after close, 5m remaining) -> sends warning once with inline keyboard.
        with patch.object(mod.time, "time", return_value=1600):
            mod.app.routes["/pull"]()
        self.assertEqual(len(sent), 1)
        self.assertTrue(sent[0][0].endswith("/sendMessage"))
        self.assertIn("5 min", sent[0][1]["text"])
        self.assertIn("inline_keyboard", sent[0][1]["reply_markup"])
        warn_labels = [
            btn["text"]
            for row in sent[0][1]["reply_markup"]["inline_keyboard"]
            for btn in row
        ]
        self.assertEqual(warn_labels, ["⏱ +30m", "⏱ +1h", "🛑 Stop Now", "🔒 Lock"])
        self.assertEqual(store["system/state"]["warned_until"], 1900)
        # Next /pull at t=1606 -> no duplicate warning!
        with patch.object(mod.time, "time", return_value=1606):
            mod.app.routes["/pull"]()
        self.assertEqual(len(sent), 1)

    def test_control_callback_extend60_cancels_close_and_edits_message(self):
        tg_calls = []

        def fake_post(url, json=None, timeout=5, headers=None):
            tg_calls.append((url, json))
            return _FakeHttpResponse(200, {"ok": True}, b'{"ok":true}')

        store = {
            "system/state": {
                "vm": "RUNNING",
                "close_at": 1900,
                "warned_until": 1900,
                "beat": 1600,
                "checked": 1600,
                "month": "1970-01",
                "used": 0,
            }
        }
        session = _FakeAuthSession(
            get_responses=[_FakeHttpResponse(200, {"status": "RUNNING", "lastStartTimestamp": "1970-01-01T00:00:00+00:00"})]
        )
        mod, req, _, _ = _load_app(
            {"MODE": "control", "PROJECT": "p1", "OWNER": "5", "BOT_TOKEN": "tok"},
            store=store,
            auth_session=session,
            requests_post=fake_post,
        )
        req.set(
            {
                "update_id": 30,
                "callback_query": {
                    "id": "cb-ext60",
                    "from": {"id": 5, "is_bot": False},
                    "message": {"message_id": 77, "chat": {"type": "private", "id": 5}},
                    "data": "ctrl:ext60",
                },
            }
        )
        with patch.object(mod.time, "time", return_value=1600):
            resp = mod.app.routes["/enqueue"]()
        self.assertEqual(resp["method"], "answerCallbackQuery")
        self.assertEqual(resp["callback_query_id"], "cb-ext60")
        self.assertEqual(resp["text"], "Session extended by +1h")
        self.assertNotIn("close_at", store["system/state"])
        self.assertEqual(store["system/state"]["stay_until"], 5200)
        self.assertEqual(len(tg_calls), 1)
        self.assertTrue(tg_calls[0][0].endswith("/editMessageText"))
        self.assertEqual(tg_calls[0][1]["message_id"], 77)
        self.assertIn("✅ Session extended by +1h.", tg_calls[0][1]["text"])
        self.assertIn("inline_keyboard", tg_calls[0][1]["reply_markup"])
        panel_labels = [
            btn["text"]
            for row in tg_calls[0][1]["reply_markup"]["inline_keyboard"]
            for btn in row
        ]
        self.assertEqual(
            panel_labels,
            ["⏱ +30m", "⏱ +1h", "🛑 Stop Now", "🔒 Lock", "🔄 Refresh"],
        )

    def test_control_callback_sleep_stops_immediately(self):
        tg_calls = []

        def fake_post(url, json=None, timeout=5, headers=None):
            tg_calls.append((url, json))
            return _FakeHttpResponse(200, {"ok": True}, b'{"ok":true}')

        store = {
            "system/state": {
                "vm": "RUNNING",
                "close_at": 1900,
                "beat": 1600,
                "busy": False,
                "checked": 1600,
                "month": "1970-01",
                "used": 0,
            }
        }
        session = _FakeAuthSession(
            get_responses=[_FakeHttpResponse(200, {"status": "RUNNING", "lastStartTimestamp": "1970-01-01T00:00:00+00:00"})],
            post_responses=[_FakeHttpResponse(200, {})],
        )
        mod, req, _, _ = _load_app(
            {"MODE": "control", "PROJECT": "p1", "OWNER": "5", "BOT_TOKEN": "tok"},
            store=store,
            auth_session=session,
            requests_post=fake_post,
        )
        req.set(
            {
                "update_id": 31,
                "callback_query": {
                    "id": "cb-sleep",
                    "from": {"id": 5, "is_bot": False},
                    "message": {"message_id": 78, "chat": {"type": "private", "id": 5}},
                    "data": "ctrl:sleep",
                },
            }
        )
        with patch.object(mod.time, "time", return_value=1600):
            resp = mod.app.routes["/enqueue"]()
        self.assertEqual(resp["method"], "answerCallbackQuery")
        self.assertEqual(resp["text"], "Shutdown started")
        self.assertEqual(len(session.post_calls), 1)
        self.assertTrue(session.post_calls[0][0].endswith("/stop"))
        self.assertEqual(len(tg_calls), 1)
        self.assertTrue(tg_calls[0][0].endswith("/editMessageText"))
        stopped_labels = [
            btn["text"]
            for row in tg_calls[0][1]["reply_markup"]["inline_keyboard"]
            for btn in row
        ]
        self.assertEqual(stopped_labels, ["🟢 Start", "🔒 Lock", "🔄 Refresh"])


if __name__ == "__main__":
    unittest.main()
