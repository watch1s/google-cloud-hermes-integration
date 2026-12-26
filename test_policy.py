from cloud.policy import validate, command, decide, LIMIT
import unittest


class Policy(unittest.TestCase):
    def setUp(self):
        self.msg = {"from":{"id":5,"is_bot":False},"chat":{"type":"private","id":5},"text":"hello"}
        self.data = {"update_id":1,"message":self.msg}

    def test_owner(self):
        self.assertTrue(validate(self.data,"key","key","5"))
        self.assertEqual(command(self.data),"task")

    def test_reject(self):
        for secret,uid in [("wrong","5"),("key","42"),("","5")]:
            self.assertFalse(validate(self.data,secret,"key",uid))
        self.msg["chat"]["type"]="group"
        self.assertFalse(validate(self.data,"key","key","5"))

    def test_start(self):
        self.assertEqual(decide({"wake":True},"TERMINATED",800),"start")
        for state in [{"wake":True,"used":LIMIT},{"wake":True,"retry":901},{}]:
            self.assertIsNone(decide(state,"TERMINATED",800))

    def test_idle(self):
        state={"beat":790,"last":440}
        self.assertEqual(decide(state,"RUNNING",800),"stop")
        for delta in [{"busy":True},{"wake":True},{"beat":500},{"last":441}]:
            self.assertIsNone(decide({**state,**delta},"RUNNING",800))

    def test_pair(self):
        self.msg["text"]="/start "+"b"*24
        self.assertEqual(command(self.data),"pair")

    def test_commands(self):
        cases = [
            ("/status", "/status"),
            ("/wake", "/wake"),
            ("/sleep", "/sleep"),
            ("/lock", "/lock"),
            ("/stay", "/stay"),
            ("/panel", "/status"),
            ("/durum", "/status"),
            ("/uyandir", "/wake"),
            ("/uyut", "/sleep"),
            ("/kilitle", "/lock"),
            ("/tut", "/stay"),
            ("plain message", "task"),
        ]
        for text, expected in cases:
            self.msg["text"] = text
            self.assertEqual(command(self.data), expected)

    def test_lock(self):
        self.msg["text"]="/lock"
        self.assertEqual(command(self.data),"/lock")
        self.assertIsNone(decide({"locked":True,"wake":True},"TERMINATED",800))
        s={"beat":799,"last":799,"sleep":True,"locked":True}
        self.assertEqual(decide(s,"RUNNING",800),"stop")
        for extra in [{"busy":True},{"pending":2},{"beat":500},{"stop_retry":880}]:
            self.assertIsNone(decide({**s,**extra},"RUNNING",800))
        self.assertIsNone(decide(s,"STOPPING",800))

    def test_meter(self):
        from cloud.policy import observe
        s={"checked":100,"used":2444,"month":"1970-01","locked":True,"wake":True}
        for vm,now in [("RUNNING",500),("RUNNING",500),("STOPPING",520),("TERMINATED",900)]:
            observe(s,{"status":vm,"lastStartTimestamp":"1970-01-01T00:07:00+00:00"},now)
            self.assertEqual(s["used"],2524)
            self.assertFalse(s["wake"])

    def test_after_final_busy_sample(self):
        from cloud.policy import heartbeat
        s={"vm":"RUNNING","last":1}
        heartbeat(s,True,900)
        self.assertIsNone(decide(s,"RUNNING",900))
        heartbeat(s,False,906)
        heartbeat(s,False,1265)
        self.assertIsNone(decide(s,"RUNNING",1265))
        heartbeat(s,False,1266)
        self.assertEqual(decide(s,"RUNNING",1266),"stop")
        heartbeat(s,True,1266)
        self.assertIsNone(decide(s,"RUNNING",1266))

    def test_mobile_key(self):
        import hashlib
        from cloud.policy import valid_phone_key
        key="a"*64
        digest=hashlib.sha256(key.encode()).hexdigest()
        self.assertTrue(valid_phone_key(key,digest))
        for value in ("","b"*64,key+"1",digest):
            self.assertFalse(valid_phone_key(value,digest))
        self.assertFalse(valid_phone_key(key,""))

    def test_phone_wake(self):
        from cloud.policy import phone_wake
        for extra,code in [({"locked":True},423),({"used":LIMIT},429),
                           ({"vm":"RUNNING"},200),({"vm":"STAGING"},202),
                           ({"vm":"RUNNING","sleep":True},409)]:
            s={"vm":"TERMINATED","last":1,**extra}
            before=s.copy()
            self.assertEqual(phone_wake(s,800)[1],code)
            self.assertEqual(s,before)
        for status in ("TERMINATED","STOPPING"):
            s={"vm":status}
            self.assertEqual(phone_wake(s,800),("queued",202))
            self.assertEqual(phone_wake(s,805),("starting",202))
            self.assertEqual(s["last"],800)
            self.assertEqual(decide(s,"TERMINATED",810),"start")

    def test_phone_close(self):
        from cloud.policy import mobile_event, CLOSE_DELAY
        self.assertEqual(CLOSE_DELAY, 900)
        s=dict(vm="RUNNING",last=0,beat=800)
        self.assertEqual(mobile_event(s,790,"open")[1],200)
        self.assertIsNone(decide(s,"RUNNING",800))
        self.assertEqual(mobile_event(s,800,"close"),("scheduled",202))
        for event in ["close","present"]:
            self.assertEqual(mobile_event(s,840,event),("ignored",200))
        s["beat"]=1690
        self.assertIsNone(decide(s,"RUNNING",1699))
        self.assertEqual(decide(s,"RUNNING",1700),"stop")
        for prop in [dict(busy=True),dict(pending=1),dict(beat=1400)]:
            self.assertIsNone(decide({**s,**prop},"RUNNING",1700))

    def test_reopen_and_fallback(self):
        from cloud.policy import mobile_event, MOBILE_LIMIT
        self.assertEqual(MOBILE_LIMIT, 7200)
        s=dict(vm="RUNNING",last=0,beat=860)
        for t,event in [(790,"open"),(800,"close"),(859,"open"),(970,"present")]:
            mobile_event(s,t,event)
        self.assertIsNone(decide(s,"RUNNING",860))
        s["beat"]=8050
        self.assertIsNone(decide(s,"RUNNING",8058))
        self.assertEqual(decide(s,"RUNNING",8059),"stop")
        for prop in [dict(sleep=True),dict(used=LIMIT)]:
            self.assertEqual(decide({**s,**prop},"RUNNING",8058),"stop")

    def test_no_accidental_start(self):
        from cloud.policy import mobile_event
        for event in ["close","present","invalid"]:
            s=dict(vm="TERMINATED")
            mobile_event(s,700,event)
            self.assertIsNone(decide(s,"TERMINATED",800))

    def test_mobile_guard(self):
        from cloud.policy import mobile_event, heartbeat, ACTIVE_EXTEND
        self.assertEqual(ACTIVE_EXTEND, 1800)
        s=dict(vm="RUNNING",last=0)
        mobile_event(s,1000,"open")
        self.assertEqual(s["foreground_until"],8200)
        heartbeat(s,False,1361)
        self.assertIsNone(decide(s,"RUNNING",1361))
        self.assertEqual(mobile_event(s,8199,"present"),("ignored",200))
        # Busy work near the 2h mark extends foreground_until by ACTIVE_EXTEND (30m), NOT full 2h.
        heartbeat(s,True,8200)
        self.assertEqual(s["foreground_until"],10000)
        self.assertIsNone(decide(s,"RUNNING",8200))
        # Finishing work does NOT immediately stop the VM 6 seconds later.
        heartbeat(s,False,8206)
        self.assertEqual(s["foreground_until"],10006)
        self.assertIsNone(decide(s,"RUNNING",8206))
        # Stops once the 30m post-activity window expires.
        heartbeat(s,False,10005)
        self.assertIsNone(decide(s,"RUNNING",10005))
        heartbeat(s,False,10006)
        self.assertEqual(decide(s,"RUNNING",10006),"stop")
        self.assertIsNone(decide({**s,"pending":1},"RUNNING",10006))

    def test_close_delay_pushes_forward_while_busy(self):
        from cloud.policy import mobile_event, heartbeat, CLOSE_DELAY
        s = dict(vm="RUNNING", last=0, beat=1000)
        mobile_event(s, 1000, "open")
        mobile_event(s, 1010, "close")
        self.assertEqual(s["close_at"], 1010 + CLOSE_DELAY)
        # Agent stays busy past original close_at.
        heartbeat(s, True, 1700)
        self.assertEqual(s["close_at"], 1700 + CLOSE_DELAY)
        heartbeat(s, False, 1710)
        self.assertEqual(s["close_at"], 1710 + CLOSE_DELAY)
        # Must NOT stop immediately after busy ends; waits full CLOSE_DELAY.
        self.assertIsNone(decide(s, "RUNNING", 1710))
        s["beat"] = 1710 + CLOSE_DELAY - 1
        self.assertIsNone(decide(s, "RUNNING", 1710 + CLOSE_DELAY - 1))
        s["beat"] = 1710 + CLOSE_DELAY
        self.assertEqual(decide(s, "RUNNING", 1710 + CLOSE_DELAY), "stop")

    def test_stay_blocks_idle_and_close_but_allows_sleep_limit_and_stale_worker(self):
        from cloud.policy import mobile_event, STAY_LIMIT
        self.assertEqual(STAY_LIMIT, 14400)
        s = dict(vm="RUNNING", last=100, beat=5000, started=100, stay_until=15400, foreground_until=2000)
        # Active /stay blocks idle/foreground_until stop.
        self.assertIsNone(decide(s, "RUNNING", 5000))
        # Mobile close during /stay clears stale mobile timers and returns stay_active.
        self.assertEqual(mobile_event(s, 5000, "close"), ("stay_active", 200))
        self.assertNotIn("foreground_until", s)
        self.assertNotIn("close_at", s)
        # Explicit /sleep and monthly LIMIT still stop during /stay.
        self.assertEqual(decide({**s, "sleep": True}, "RUNNING", 5000), "stop")
        self.assertEqual(decide({**s, "used": LIMIT}, "RUNNING", 5000), "stop")
        # Dead/crashed worker past STALE_FORCE_STOP overrides /stay fail-safe.
        self.assertEqual(decide(s, "RUNNING", 5600), "stop")
        # Once stay_until expires with fresh beat and idle, normal stop applies.
        s_exp = {**s, "beat": 15400}
        self.assertEqual(decide(s_exp, "RUNNING", 15400), "stop")

    def test_observe_preserves_stay_until_while_wake_is_true(self):
        from cloud.policy import observe
        s = {"checked": 100, "used": 0, "month": "1970-01", "wake": True, "stay_until": 15000}
        observe(s, {"status": "TERMINATED"}, 200)
        self.assertEqual(s.get("stay_until"), 15000)
        s["wake"] = False
        observe(s, {"status": "TERMINATED"}, 210)
        self.assertNotIn("stay_until", s)

    def test_callback_commands_and_passthrough(self):
        cb_base = {
            "update_id": 99,
            "callback_query": {
                "id": "cb1",
                "from": {"id": 5, "is_bot": False},
                "message": {"message_id": 10, "chat": {"type": "private", "id": 5}},
                "data": "",
            },
        }
        for raw, expected in [
            ("ctrl:ext30", "cb:ext30"),
            ("ctrl:ext60", "cb:ext60"),
            ("ctrl:sleep", "cb:sleep"),
            ("ctrl:lock", "cb:lock"),
            ("ctrl:wake", "cb:wake"),
            ("ctrl:status", "cb:status"),
            ("hermes:other_button", "task"),
        ]:
            cb_base["callback_query"]["data"] = raw
            self.assertEqual(command(cb_base), expected)

    def test_should_warn_at_10m_for_close_and_5m_before_session_end(self):
        from cloud.policy import should_warn, WARN_BEFORE, CLOSE_DELAY
        self.assertEqual(WARN_BEFORE, 300)
        self.assertEqual(CLOSE_DELAY, 900)
        # Close at t=1000 -> close_at=1900; 10m later (t=1600) has 5m left -> warn!
        s = {"vm": "RUNNING", "close_at": 1900, "beat": 1590, "busy": False}
        self.assertIsNone(should_warn(s, "RUNNING", 1599))
        self.assertEqual(should_warn(s, "RUNNING", 1600), ("close", 1900))
        # No duplicate warning once warned_until matches deadline.
        self.assertIsNone(should_warn({**s, "warned_until": 1900}, "RUNNING", 1650))
        # Suppressed when busy, pending, sleep, locked, stale beat, or not RUNNING.
        for extra in [{"busy": True}, {"pending": 1}, {"sleep": True}, {"locked": True}, {"beat": 1000}]:
            self.assertIsNone(should_warn({**s, **extra}, "RUNNING", 1600))
        self.assertIsNone(should_warn(s, "TERMINATED", 1600))
        # 2h mobile session warns 5m before expiry.
        s_mob = {"vm": "RUNNING", "foreground_until": 8200, "beat": 7895, "busy": False}
        self.assertIsNone(should_warn(s_mob, "RUNNING", 7899))
        self.assertEqual(should_warn(s_mob, "RUNNING", 7900), ("mobile", 8200))
        # Stay session warns 5m before expiry.
        s_stay = {"vm": "RUNNING", "stay_until": 5000, "beat": 4700, "busy": False}
        self.assertEqual(should_warn(s_stay, "RUNNING", 4700), ("stay", 5000))

    def test_extend_session_cancels_close_and_caps_at_max_extend(self):
        from cloud.policy import extend_session, MAX_EXTEND
        self.assertEqual(MAX_EXTEND, 6 * 3600)
        # Extending while close_at is active cancels close_at and starts stay_until from now.
        s = {"vm": "RUNNING", "close_at": 1900, "warned_until": 1900, "sleep": False}
        until = extend_session(s, 1600, 3600)
        self.assertEqual(until, 5200)
        self.assertEqual(s["stay_until"], 5200)
        self.assertNotIn("close_at", s)
        self.assertNotIn("warned_until", s)
        # Second click adds on top of existing stay_until.
        until2 = extend_session(s, 1610, 1800)
        self.assertEqual(until2, 7000)
        # Never exceeds now + MAX_EXTEND (6h).
        capped = extend_session(s, 1610, 10 * 3600)
        self.assertEqual(capped, 1610 + MAX_EXTEND)

    def test_valid_webhook_secret_and_update_split(self):
        from cloud.policy import valid_webhook_secret, valid_update
        self.assertTrue(valid_webhook_secret("key", "key"))
        for supplied, expected in [("wrong", "key"), ("", "key"), ("key", "")]:
            self.assertFalse(valid_webhook_secret(supplied, expected))
        self.assertTrue(valid_update(self.data, "5"))
        self.assertFalse(valid_update(self.data, "42"))
        photo_update = {
            "update_id": 2,
            "message": {
                "from": {"id": 5, "is_bot": False},
                "chat": {"type": "private", "id": 5},
                "photo": [{"file_id": "abc"}],
            },
        }
        self.assertFalse(valid_update(photo_update, "5"))

    def test_observe_tracks_started_and_resets_on_terminated(self):
        from cloud.policy import observe
        s = {"checked": 100, "used": 0, "month": "1970-01"}
        observe(s, {"status": "RUNNING", "lastStartTimestamp": "1970-01-01T00:07:00+00:00"}, 500)
        self.assertEqual(s["started"], 420)
        observe(s, {"status": "TERMINATED", "lastStartTimestamp": "1970-01-01T00:07:00+00:00"}, 900)
        self.assertEqual(s["started"], 0)

    def test_stale_heartbeat_force_stop(self):
        from cloud.policy import BEAT_FRESH, STALE_FORCE_STOP
        self.assertEqual(BEAT_FRESH, 100)
        self.assertEqual(STALE_FORCE_STOP, 600)
        # Fresh busy heartbeat is always protected even on sleep/lock/LIMIT.
        fresh_busy = {"beat": 1000, "started": 900, "last": 1000, "busy": True, "sleep": True, "locked": True, "used": LIMIT}
        self.assertIsNone(decide(fresh_busy, "RUNNING", 1050))
        # Stale heartbeat below STALE_FORCE_STOP is still protected.
        stale_grace = {"beat": 1000, "started": 900, "last": 1000, "busy": True, "sleep": True, "locked": True}
        self.assertIsNone(decide(stale_grace, "RUNNING", 1599))
        # Stale heartbeat at/past STALE_FORCE_STOP triggers stop for sleep, LIMIT, or idle (even if stale busy=True).
        self.assertEqual(decide(stale_grace, "RUNNING", 1600), "stop")
        self.assertEqual(decide({"beat": 1000, "started": 900, "last": 1000, "busy": True}, "RUNNING", 1600), "stop")
        self.assertEqual(decide({"beat": 1000, "started": 900, "last": 1550, "used": LIMIT}, "RUNNING", 1600), "stop")
        self.assertIsNone(decide({**stale_grace, "pending": 1}, "RUNNING", 1600))
        # Worker dead since boot (beat=0, started known).
        boot_dead = {"beat": 0, "started": 1000, "last": 1000, "sleep": True}
        self.assertIsNone(decide(boot_dead, "RUNNING", 1599))
        self.assertEqual(decide(boot_dead, "RUNNING", 1600), "stop")
        # Unknown timestamps (neither beat nor started recorded) must not blindly force-stop.
        self.assertIsNone(decide({"beat": 0, "last": 1000, "sleep": True}, "RUNNING", 2000))

