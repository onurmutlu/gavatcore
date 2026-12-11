"""Real ASGI routing, persistent SQLite and fake Telegram only."""
import os
import sys
import tempfile
import unittest
import uuid
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import httpx

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"gavatcore-api"))
os.environ.setdefault("GAVATCORE_ENV_FILE","")
os.environ.setdefault("DATABASE_URL","sqlite+aiosqlite:///:memory:")
from fastapi import FastAPI
from app.routes import paid_media
from app.core.dependencies import get_current_user

class ApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.env=patch.dict(os.environ,{"PAID_MEDIA_OWNER_ID":"7","PAID_MEDIA_OPERATOR_KEY":"x"*40,"PAID_MEDIA_DB":self.tmp.name+"/queue.sqlite3","PAID_MEDIA_LIVE":"0"})
        self.env.start()
        self.preview=patch.object(paid_media.settings,"PANEL_LOCAL_PREVIEW",False);self.preview.start()
        app=FastAPI();app.include_router(paid_media.router)
        app.dependency_overrides[get_current_user]=lambda:SimpleNamespace(id=7)
        self.client=httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test",headers={"X-Paid-Media-Key":"x"*40})

    async def asyncTearDown(self):
        await self.client.aclose();self.preview.stop();self.env.stop();self.tmp.cleanup()

    async def test_draft_upload_approval_flow(self):
        r=await self.client.post("/library",content=b"\xff\xd8\xffsample")
        self.assertEqual(r.status_code,201)
        item=r.json(); ref=item["id"]
        r=await self.client.get("/library/"+ref)
        self.assertEqual(r.content,b"\xff\xd8\xffsample")
        self.assertEqual(r.headers["cache-control"],"no-store")
        due=datetime.now(timezone.utc).isoformat()
        body={"request_id":str(uuid.uuid4()),"stars":100,"media":[{"type":"photo","media":ref}],"caption":"test","due":due,"confirm":True}
        r=await self.client.post("/posts",json=body);self.assertEqual(r.status_code,201);post=r.json()["id"]
        self.assertEqual((await self.client.post("/posts",json=body)).json()["id"],post)
        self.assertEqual((await self.client.get("/posts")).json()[0]["status"],"draft")
        self.assertEqual((await self.client.delete("/library/"+ref)).status_code,409)
        self.assertEqual((await self.client.post("/posts/"+post+"/approve",json={"due":due,"confirm":True})).status_code,409)
        with patch.dict(os.environ,{"PAID_MEDIA_LIVE":"1"}),patch.object(paid_media,"check_channel",return_value=-100123):
            self.assertEqual((await self.client.post("/posts/"+post+"/approve",json={"due":due,"confirm":True})).status_code,200)
        self.assertEqual((await self.client.get("/posts")).json()[0]["status"],"scheduled")
        self.assertEqual((await self.client.delete("/posts/"+post)).status_code,200)
        self.assertEqual((await self.client.delete("/library/"+ref)).status_code,200)

    async def test_key_and_upload_validation(self):
        self.assertEqual((await self.client.get("/library",headers={"X-Paid-Media-Key":"wrong"})).status_code,403)
        self.assertEqual((await self.client.post("/library",content=b"<script>")).status_code,422)
        with patch.object(paid_media,"MAX_UPLOAD",3):
            self.assertEqual((await self.client.post("/library",content=b"four")).status_code,413)
