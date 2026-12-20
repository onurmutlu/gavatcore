from concurrent.futures import ThreadPoolExecutor
from character_engine.adaptive_budget import BudgetLedger

def test_budget(tmp_path):
    path=str(tmp_path/"budget.sqlite")
    ledger=BudgetLedger(path,100,lambda *a:30)
    with ThreadPoolExecutor(max_workers=8) as pool:
        results=list(pool.map(lambda _:ledger.reserve("test",300),range(10)))
    assert sum(results)==3
    assert BudgetLedger(path,100,lambda *a:30).reserved()==90
    assert not ledger.reserve("test",300)
