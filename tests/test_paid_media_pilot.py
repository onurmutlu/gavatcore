import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "gavatcore-api"))
from app.services.paid_media import Queue, validate, check_channel

class PaidMediaTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.queue = Queue(Path(self.tmp.name) / "queue.db")
        self.env = patch.dict(os.environ, {"PAID_MEDIA_CHANNEL_ID": "-100123"})
        self.env.start()
        self.calls = []
        self.media = [{"type":"photo","media":"photo_file_id_123"}, {"type":"video","media":"video_file_id_123"}]
    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()
    def api(self, method, **payload):
        self.calls.append((method,payload))
        return {"getChat":{"id":-100123,"type":"channel","username":"harikakanalim"},
                "getMe":{"id":123},"getChatMember":{"status":"administrator","can_post_messages":True},
                "sendPaidMedia":{"message_id":99}}[method]
    def create(self, due=None):
        return self.queue.create(7, 100,self.media,"caption",time.time() if due is None else due)
    def test_validations(self):
        for price in (0,25001,True,1.5):
            with self.assertRaises(ValueError): validate(price,self.media,"")
        for media in ([],self.media*6,[{"type":"photo","media":"https://example.org/a"}]):
            with self.assertRaises(ValueError): validate(100,media,"")
    def test_disabled_future_and_album(self):
        self.create(time.time()+100)
        self.create()
        self.assertFalse(self.queue.run_one(7,self.api))
        self.assertEqual(self.calls,[])
        self.assertTrue(self.queue.run_one(7,self.api,enabled=True))
        self.assertFalse(self.queue.run_one(7,self.api,enabled=True))
        method,payload=self.calls[-1]
        self.assertEqual(method,"sendPaidMedia")
        self.assertEqual(payload["star_count"],100)
        self.assertEqual(payload["media"],self.media)
        self.assertEqual(self.queue.history(7)[0]["message_id"],99)
    def test_cancel_and_isolation(self):
        id=self.create()
        self.assertEqual(self.queue.history(8),[])
        self.assertFalse(self.queue.cancel(8,id))
        self.assertTrue(self.queue.cancel(7,id))
        self.assertFalse(self.queue.run_one(7,self.api,enabled=True))
    def test_wrong_channel_never_sends(self):
        self.create()
        with patch.dict(os.environ,{"PAID_MEDIA_CHANNEL_ID":"-100456"}):
            self.queue.run_one(7,self.api,enabled=True)
        self.assertEqual(self.queue.history(7)[0]["status"],"failed")
        self.assertNotIn("sendPaidMedia",[m for m,p in self.calls])
    def test_ambiguous_send_never_retries(self):
        self.create()
        def fail(method,**payload):
            if method=="sendPaidMedia": raise TimeoutError()
            return self.api(method,**payload)
        self.assertTrue(self.queue.run_one(7,fail,enabled=True))
        self.assertEqual(self.queue.history(7)[0]["status"],"unknown")
        self.assertFalse(self.queue.run_one(7,fail,enabled=True))
    def test_missing_permission(self):
        def api(method,**payload):
            if method=="getChatMember": return {"status":"administrator","can_post_messages":False}
            return self.api(method,**payload)
        with self.assertRaises(RuntimeError): check_channel(api)
