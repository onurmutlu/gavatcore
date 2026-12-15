"""Bot supervisor izolasyon testleri (Telegram'a bağlanmaz; sahte botlarla çalışır)."""
import importlib.util
import os
import signal
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SUP = ROOT / "launchers/bot_supervisor.py"


def load():
    spec = importlib.util.spec_from_file_location("bot_supervisor", SUP)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def sandbox(tmp_path):
    (tmp_path / "bots").mkdir()
    (tmp_path / "bots/crash.py").write_text(
        "import sys,time\nopen('runs.txt','a').write('x\\n')\ntime.sleep(0.2)\nsys.exit(int(sys.argv[1]) if len(sys.argv)>1 else 1)\n")
    (tmp_path / "bots/forever.py").write_text("import time\nwhile True: time.sleep(0.2)\n")
    return tmp_path


def keeper_proc(root: Path, name: str, bot: dict) -> subprocess.Popen:
    """Bekçiyi, yolları sandbox'a çevrilmiş ayrı bir süreçte çalıştır."""
    code = textwrap.dedent(f"""
        import importlib.util, sys
        from pathlib import Path
        spec = importlib.util.spec_from_file_location("s", {str(SUP)!r})
        m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
        r = Path({str(root)!r})
        m.ROOT, m.STATE, m.LOGS, m.BACKOFF = r, r / "state", r / "logs", [0]
        sys.exit(m.run_keeper({name!r}, {bot!r}))
    """)
    return subprocess.Popen([sys.executable, "-c", code])


def stop(root: Path, name: str, proc: subprocess.Popen) -> int:
    (root / "state" / f"{name}.stopped").write_text("1")
    if proc.poll() is None:
        proc.send_signal(signal.SIGTERM)
    return proc.wait(timeout=20)


def test_registry_rejects_shared_session(sandbox):
    m = load()
    bots = {"a": {"command": ["bots/forever.py"], "session": "sessions/_1"},
            "b": {"command": ["bots/forever.py"], "session": "sessions/_1.session"}}
    with pytest.raises(ValueError, match="Oturum çakışması"):
        m.validate_registry(bots, root=sandbox)


def test_registry_rejects_missing_script(sandbox):
    m = load()
    with pytest.raises(ValueError, match="bulunamadı"):
        m.validate_registry({"a": {"command": ["yok.py"], "session": None}}, root=sandbox)


def test_real_config_is_valid():
    m = load()
    assert "bal" in m.load_registry()


def test_crashing_bot_is_restarted(sandbox):
    p = keeper_proc(sandbox, "crashy", {"command": ["bots/crash.py", "1"], "session": "sessions/_c"})
    time.sleep(3)
    stop(sandbox, "crashy", p)
    assert len((sandbox / "runs.txt").read_text().splitlines()) >= 2


def test_no_restart_exit_code(sandbox):
    p = keeper_proc(sandbox, "noauth", {"command": ["bots/crash.py", "2"], "session": "sessions/_n",
                                        "no_restart_exit_codes": [2]})
    assert p.wait(timeout=10) == 0
    assert len((sandbox / "runs.txt").read_text().splitlines()) == 1


def test_stopping_one_bot_leaves_other_running(sandbox):
    a = keeper_proc(sandbox, "a", {"command": ["bots/forever.py"], "session": "sessions/_a"})
    b = keeper_proc(sandbox, "b", {"command": ["bots/forever.py"], "session": "sessions/_b"})
    time.sleep(1.5)
    stop(sandbox, "a", a)
    time.sleep(1)
    assert b.poll() is None, "b botu a durdurulunca kapanmamalı"
    stop(sandbox, "b", b)


def test_same_session_cannot_run_twice(sandbox):
    a = keeper_proc(sandbox, "a", {"command": ["bots/forever.py"], "session": "sessions/_x"})
    time.sleep(1.5)
    b = keeper_proc(sandbox, "b", {"command": ["bots/forever.py"], "session": "sessions/_x"})
    assert b.wait(timeout=10) == 3
    assert a.poll() is None
    stop(sandbox, "a", a)


def test_keeper_kills_bot_process_on_stop(sandbox):
    a = keeper_proc(sandbox, "a", {"command": ["bots/forever.py"], "session": None})
    time.sleep(1.5)
    out = subprocess.run(["pgrep", "-f", "bots/forever.py"], capture_output=True, text=True).stdout.split()
    stop(sandbox, "a", a)
    time.sleep(0.5)
    for pid in out:
        with pytest.raises(ProcessLookupError):
            os.kill(int(pid), 0)
