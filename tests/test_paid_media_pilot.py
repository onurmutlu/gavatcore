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

class ProductionQueueTests(unittest.TestCase):
    setUp = PaidMediaTests.setUp
    tearDown = PaidMediaTests.tearDown
    api = PaidMediaTests.api
    def test_upload_album_and_multipart(self):
        from app.services.paid_media import multipart
        from email.parser import BytesParser
        from email.policy import default
        png = b"\x89PNG\r\n\x1a\n" + b"sample"
        mp4 = b"\x00\x00\x00\x18ftypmp42"
        one = self.queue.upload(7, png)
        two = self.queue.upload(7, mp4)
        media = [{"type":"photo","media":one["id"]},{"type":"video","media":two["id"]}]
        id = self.queue.create(7, 200, media, "caption", time.time(), draft=True)
        self.assertFalse(self.queue.run_one(7,self.api,enabled=True))
        self.assertFalse(self.queue.delete_upload(7,one["id"]))
        self.assertFalse(self.queue.approve(8,id,time.time()))
        self.assertTrue(self.queue.approve(7,id,time.time()))
        self.assertTrue(self.queue.run_one(7,self.api,enabled=True))
        method,payload=self.calls[-1]
        files=payload.pop("files")
        body,ctype=multipart(payload,files)
        msg=BytesParser(policy=default).parsebytes(("Content-Type: "+ctype+"\r\nMIME-Version: 1.0\r\n\r\n").encode()+body)
        parts={p.get_param("name",header="content-disposition"):p.get_payload(decode=True) for p in msg.iter_parts()}
        self.assertEqual(parts["file0"],png)
        self.assertEqual(parts["file1"],mp4)
        self.assertIn(b"attach://file0",parts["media"])
        self.assertTrue(self.queue.delete_upload(7,one["id"]))

    def test_upload_isolation_and_type_validation(self):
        with self.assertRaises(ValueError): self.queue.upload(7,b"<html>bad</html>")
        item=self.queue.upload(7,b"\xff\xd8\xffsample")
        self.assertEqual(self.queue.library(8),[])
        self.assertFalse(self.queue.delete_upload(8,item["id"]))
        with self.assertRaises(ValueError):
            self.queue.create(8,50,[{"type":"photo","media":item["id"]}],"",time.time())
        with self.assertRaises(ValueError):
            self.queue.create(7,50,[{"type":"video","media":item["id"]}],"",time.time())

    def test_idempotent_and_stale_schedule(self):
        now=time.time()
        first=self.queue.create(7,50,self.media,"same",now,draft=True,request_id="one")
        second=self.queue.create(7,50,self.media,"same",now,draft=True,request_id="one")
        self.assertEqual(first,second)
        self.assertEqual(len(self.queue.history(7)),1)
        self.assertTrue(self.queue.approve(7,first,now))
        with patch("app.services.paid_media.time.time",return_value=now+301):
            self.assertFalse(self.queue.run_one(7,self.api,enabled=True))
        self.assertEqual(self.queue.history(7)[0]["status"],"draft")

    def test_legacy_queue_migration_requires_approval(self):
        import sqlite3
        path=Path(self.tmp.name)/"legacy.db"
        with sqlite3.connect(path) as db:
            db.execute("CREATE TABLE paid_posts(id TEXT PRIMARY KEY,owner INTEGER,stars INTEGER,media TEXT,caption TEXT,due REAL,status TEXT,message_id INTEGER,created REAL)")
            db.execute("INSERT INTO paid_posts VALUES('old',7,100,'[]','',?,'scheduled',NULL,?)",(time.time(),time.time()))
        queue=Queue(path)
        self.assertEqual(queue.history(7)[0]["status"],"draft")
        self.assertFalse(queue.run_one(7,self.api,enabled=True))
