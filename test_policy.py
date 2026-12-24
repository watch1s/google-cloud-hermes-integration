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
            ("/durum", "/status"),
            ("/uyandir", "/wake"),
            ("/uyut", "/sleep"),
            ("/kilitle", "/lock"),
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
        from cloud.policy import mobile_event
        s=dict(vm="RUNNING",last=0,beat=800)
        self.assertEqual(mobile_event(s,790,"open")[1],200)
        self.assertIsNone(decide(s,"RUNNING",800))
        self.assertEqual(mobile_event(s,800,"close"),("scheduled",202))
        for event in ["close","present"]:
            self.assertEqual(mobile_event(s,840,event),("ignored",200))
        self.assertIsNone(decide(s,"RUNNING",859))
        self.assertEqual(decide(s,"RUNNING",860),"stop")
        for prop in [dict(busy=True),dict(pending=1),dict(beat=600)]:
            self.assertIsNone(decide({**s,**prop},"RUNNING",860))

    def test_reopen_and_fallback(self):
        from cloud.policy import mobile_event
        s=dict(vm="RUNNING",last=0,beat=860)
        for t,event in [(790,"open"),(800,"close"),(859,"open"),(970,"present")]:
            mobile_event(s,t,event)
        self.assertIsNone(decide(s,"RUNNING",860))
        s["beat"]=2650
        self.assertIsNone(decide(s,"RUNNING",2658))
        self.assertEqual(decide(s,"RUNNING",2659),"stop")
        for prop in [dict(sleep=True),dict(used=LIMIT)]:
            self.assertEqual(decide({**s,**prop},"RUNNING",2658),"stop")

    def test_no_accidental_start(self):
        from cloud.policy import mobile_event
        for event in ["close","present","invalid"]:
            s=dict(vm="TERMINATED")
            mobile_event(s,700,event)
            self.assertIsNone(decide(s,"TERMINATED",800))

    def test_mobile_guard(self):
        from cloud.policy import mobile_event, heartbeat
        s=dict(vm="RUNNING",last=0)
        mobile_event(s,1000,"open")
        self.assertEqual(s["foreground_until"],2800)
        heartbeat(s,False,1361)
        self.assertIsNone(decide(s,"RUNNING",1361))
        self.assertEqual(mobile_event(s,2799,"present"),("ignored",200))
        heartbeat(s,True,2800)
        self.assertIsNone(decide(s,"RUNNING",2800))
        heartbeat(s,False,2806)
        self.assertEqual(decide(s,"RUNNING",2806),"stop")
        self.assertIsNone(decide({**s,"pending":1},"RUNNING",2806))
