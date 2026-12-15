import sqlite3
import tempfile
import unittest
from pathlib import Path
from remote_hive.pipeline import Hive, Budget, job_manifest

def pair(q="How do I open a support ticket?", a="Use the support menu."):
    return {"question":q,"answer":a,"kind":"technical","origin":"synthetic_authored"}

class RemoteHiveTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_shared_review_scope_revoke(self):
        tmp_path = self.root
        path = tmp_path/"hive.db"
        a = Hive(path,"tenant-a","general_support")
        b = Hive(path,"tenant-a","general_support")
        c = Hive(path,"tenant-b","general_support")
        d = Hive(path,"tenant-a","business_support")
        uid = a.propose(pair(),"author")
        assert b.lookup(pair()["question"]) is None
        with self.assertRaises(ValueError): a.decide(uid,"approved","author")
        with self.assertRaises(ValueError): c.decide(uid,"approved","reviewer")
        a.decide(uid,"approved","reviewer")
        assert b.lookup(pair()["question"]) == pair()["answer"]
        assert c.snapshot([])["examples"] == d.snapshot([])["examples"] == []
        a.decide(uid,"revoked","reviewer")
        assert b.lookup(pair()["question"]) is None
        for h in (a,b,c,d): h.close()

    def test_source_and_holdout(self):
        tmp_path = self.root
        h = Hive(tmp_path/"h.db","a","general_support")
        with self.assertRaises(ValueError): h.propose(dict(pair(),origin="private_chat"),"author")
        with self.assertRaises(ValueError): h.propose(dict(pair(),user_id="x"),"author")
        with self.assertRaises(ValueError): h.propose(pair(a="email me at test@example.com"),"author")
        uid = h.propose(pair(),"author")
        h.decide(uid,"approved","reviewer")
        with self.assertRaises(ValueError): h.snapshot([pair()["question"].upper()])
        snap = h.snapshot([])
        plan = job_manifest(snap,"a"*40,20,80)
        assert plan["auto_deploy"] is False
        snap["examples"][0]["answer"] = "tampering"
        with self.assertRaises(ValueError): job_manifest(snap,"a"*40,20,80)
        h.close()

    def test_budget_persists_and_counts_all_runs(self):
        tmp_path = self.root
        p = tmp_path/"budget.db"
        a = Budget(p)
        a.record_prior("previous",200)
        with self.assertRaises(ValueError): a.reserve("job",1,30,5,prior_spend_verified=False)
        assert a.reserve("job",1,30,5,prior_spend_verified=True) == 55
        b = Budget(p)
        with self.assertRaises(ValueError): b.reserve("other",1,30,0,prior_spend_verified=True)
        assert b.settle("job",40)
        assert a.recorded() == 240
        assert a.reserve("other",1,30,5,prior_spend_verified=True) == 55
        assert b.settle("other",70) is False
        with self.assertRaises(ValueError): a.reserve("third",1,1,0,prior_spend_verified=True)
        a.close(); b.close()

    def test_duplicate_approved_question_and_tamper(self):
        tmp_path = self.root
        h = Hive(tmp_path/"h.db","a","general_support")
        u = h.propose(pair(),"author"); h.decide(u,"approved","reviewer")
        v = h.propose(pair(a="Open the help menu."),"author")
        with self.assertRaises(sqlite3.IntegrityError): h.decide(v,"approved","reviewer")
        with h.db: h.db.execute("UPDATE hive SET answer='tampered' WHERE id=?", (u,))
        with self.assertRaises(ValueError): h.snapshot([])
        h.close()
