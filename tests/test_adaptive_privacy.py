from character_engine.adaptive_privacy import training_candidate, mask

def test_no_consent():
    def forbidden(*args):
        raise AssertionError("Must not process")
    assert training_candidate("hello","hi",training_consent=False,operator_consent=True,local_generalizer=forbidden) is None

def test_masked_candidate():
    def generalize(a,b):
        assert "alice@example.com" not in a
        assert "@alice" not in b
        return {"input":"Contact request","output":"Use official support"}
    result=training_candidate("alice@example.com","Ask @alice",training_consent=True,operator_consent=True,local_generalizer=generalize)
    assert result["status"]=="pending_privacy_review"

def test_mask():
    assert "12345678901" not in mask("ID 12345678901")
    assert "https://" not in mask("https://example.com/private")
