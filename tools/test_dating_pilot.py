import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
from apis.dating_pilot import create_dating_router


class PilotTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.env=patch.dict(os.environ, {"DATING_PILOT_ENABLED":"1","DATING_PILOT_SECRET":"s"*40,
                                        "DATING_PILOT_REVIEWED_ADULT_IDS":"1,2"}, clear=False)
        self.env.start()
        app=FastAPI()
        app.include_router(create_dating_router(lambda data, token: {"id":int(data)} if data.isdigit() else None,
                                                "test-bot",Path(self.tmp.name)))
        self.client=TestClient(app)
        self.h1={"X-Telegram-Init-Data":"1"}
        self.h2={"X-Telegram-Init-Data":"2"}
    def tearDown(self):
        self.client.close()
        self.env.stop()
        self.tmp.cleanup()
    def profile(self, name, age, gender, seeking, **extra):
        return dict(name=name, age=age, gender=gender, seeking=[seeking],
                    opt_in=True, adult_confirmed=True, noncommercial=True, **extra)
    def test_closed_by_default_and_auth(self):
        self.assertEqual(self.client.get("/api/dating/me").status_code,401)
        self.assertEqual(self.client.get("/api/dating/me",headers={"X-Telegram-Init-Data":"3"}).status_code,403)
        with patch.dict(os.environ,{"DATING_PILOT_ENABLED":"0"}):
            self.assertEqual(self.client.get("/api/dating/me",headers=self.h1).status_code,503)
    def test_flow(self):
        a=self.profile("Demo A",46,"man","woman")
        b=self.profile("Demo B",35,"woman","man")
        self.assertEqual(self.client.post("/api/dating/register",headers=self.h1,json=a).status_code,201)
        self.assertEqual(self.client.post("/api/dating/register",headers=self.h2,json=b).status_code,201)
        self.assertEqual(self.client.post("/api/dating/register",headers=self.h1,json=a).status_code,409)
        target=self.client.get("/api/dating/discover",headers=self.h1).json()["profiles"][0]
        reverse=self.client.get("/api/dating/discover",headers=self.h2).json()["profiles"][0]
        self.assertEqual(target["name"],"Demo B")
        self.assertFalse(self.client.post("/api/dating/like",headers=self.h1,json={"id":target["id"]}).json()["matched"])
        self.assertTrue(self.client.post("/api/dating/like",headers=self.h2,json={"id":reverse["id"]}).json()["matched"])
        self.assertEqual(self.client.delete("/api/dating/me",headers=self.h2).status_code,200)
        self.assertEqual(self.client.get("/api/dating/discover",headers=self.h1).json()["profiles"],[])
    def test_underage_and_opt_out(self):
        p=self.profile("Demo",17,"woman","man")
        self.assertEqual(self.client.post("/api/dating/register",headers=self.h1,json=p).status_code,422)
        p["age"]=25;p["opt_in"]=False
        self.assertEqual(self.client.post("/api/dating/register",headers=self.h1,json=p).status_code,422)

if __name__=="__main__":
    unittest.main()
