"""Conservative prepaid reservation ledger, integer micro-USD."""
import sqlite3
from pathlib import Path
from contextlib import closing

class BudgetLedger:
    def __init__(self,path,cap_microusd,quote):
        if not Path(path).is_absolute() or type(cap_microusd) is not int or cap_microusd<0:
            raise ValueError("Invalid budget configuration")
        self.path,self.cap,self.quote=path,cap_microusd,quote
        with closing(sqlite3.connect(path,timeout=5)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS adaptive_budget (id INTEGER PRIMARY KEY CHECK(id=1), reserved INTEGER NOT NULL)")
            db.execute("INSERT OR IGNORE INTO adaptive_budget VALUES(1,0)")

    def reserve(self,model,max_output_tokens):
        # Quote must include a conservative upper bound for input and output.
        cost=self.quote(model,max_output_tokens)
        if type(cost) is not int or cost<=0:
            return False
        with closing(sqlite3.connect(self.path,timeout=5)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            cur=db.execute("UPDATE adaptive_budget SET reserved=reserved+? WHERE id=1 AND reserved<=?",
                           (cost,self.cap-cost))
            return cur.rowcount==1

    def reserved(self):
        with closing(sqlite3.connect(self.path,timeout=5)) as db:
            return db.execute("SELECT reserved FROM adaptive_budget WHERE id=1").fetchone()[0]
