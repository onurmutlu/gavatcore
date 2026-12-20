import pytest
from character_engine.adaptive_worker_feedback import submit_feedback

def test_default_deny(tmp_path):
    path=str(tmp_path/"db")
    args=(path,1,2,3,"question","corrected")
    assert submit_feedback(*args,actor="op",authorize=lambda *a:True,client=None,model="test",enabled=True) is None
    with pytest.raises(PermissionError):
        submit_feedback(*args,actor="other",authorize=lambda *a:False,client=None,model="test")
    assert not (tmp_path/"db").exists()
