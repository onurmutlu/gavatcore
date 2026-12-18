import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "onboarding"))

import new_showgirl as n  # noqa: E402


@pytest.fixture()
def tree(tmp_path):
    (tmp_path / "data/personas").mkdir(parents=True)
    (tmp_path / "config").mkdir()
    shutil.copy(ROOT / "data/personas/bal.json", tmp_path / "data/personas/bal.json")
    shutil.copy(ROOT / "config/bal_shop.json", tmp_path / "config/bal_shop.json")
    return tmp_path


def test_generates_safe_files(tree):
    assert n.main(["lara_x", "--display", "Lara X", "--username", "@larax_official", "--phone", "+905550001122"], root=tree) == 0
    persona = json.loads((tree / "data/personas/lara_x.json").read_text(encoding="utf-8"))
    assert persona["autospam"] is False and persona["group_spam_enabled"] is False
    assert persona["spam_groups"] == [] and persona["needs_review"] is True
    assert persona["username"] == "larax_official" and persona["phone"] == "+905550001122"
    assert "balkutusuu" not in json.dumps(persona, ensure_ascii=False).lower()
    assert "yapay zekâ" in persona["persona"]["gpt_prompt"]
    shop = json.loads((tree / "config/lara_x_shop.json").read_text(encoding="utf-8"))
    assert shop["sales_enabled"] is False and all(p["stars"] is None for p in shop["products"].values())
    assert "balkutusuu" not in json.dumps(shop, ensure_ascii=False).lower()
    assert (tree / "reports/lara_x_kurulum_raporu.md").read_text(encoding="utf-8").startswith("# Lara X")


def test_never_overwrites_existing(tree):
    path = tree / "data/personas/lara_x.json"
    path.write_text("{}", encoding="utf-8")
    n.main(["lara_x", "--display", "Lara X", "--username", "larax_official"], root=tree)
    assert path.read_text(encoding="utf-8") == "{}"


@pytest.mark.parametrize("slug", ["Lara", "1abc", "a", "bad-slug"])
def test_rejects_bad_slug(tree, slug):
    with pytest.raises(SystemExit):
        n.main([slug, "--display", "X", "--username", "valid_name"], root=tree)
