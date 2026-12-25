import json
import socket
import subprocess
import sys
import time

import pytest
from aimi.cli import demo
from aimi.core import db


def port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def test_busy_port_is_untouched(tmp_path):
    (tmp_path / "index.html").write_text("<app-root></app-root>")
    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        other.listen()
        with pytest.raises(OSError):
            demo.start(tmp_path, other.getsockname()[1], time.perf_counter(), tmp_path)
        assert not demo.read_state(tmp_path)
        assert other.getsockname()[1] > 0


@pytest.mark.system
def test_launch_rollback_on_timeout(tmp_path):
    (tmp_path / "index.html").write_text("<app-root></app-root>")
    with pytest.raises(TimeoutError):
        demo.start(tmp_path, port(), time.perf_counter(), site=tmp_path, timeout=0)
    assert not demo.read_state(tmp_path)
    assert not list(tmp_path.glob("*.pulse"))


@pytest.mark.system
def test_cli_start_stop_reopen(tmp_path):
    assert (demo.SITE / "index.html").is_file(), "Build the production client first"
    number = port()

    def cli(action):
        return subprocess.run(
            [
                sys.executable,
                "-m",
                "aimi.cli.main",
                "demo",
                action,
                "--home",
                str(tmp_path),
                "--port",
                str(number),
            ],
            capture_output=True,
            check=False,
            text=True,
            timeout=110,
        )

    db_path = tmp_path / "aimi.db"
    try:
        for attempt in range(2):
            start = cli("start")
            assert start.returncode == 0, start.stderr
            assert f"http://127.0.0.1:{number}/" in start.stdout
            print(start.stdout.splitlines()[0])
            children = demo.owned(demo.read_state(tmp_path))
            processes = demo.owned(demo.read_state(tmp_path), include_interpreters=True)
            assert len(children) == 3 and demo.ready(number)
            assert cli("start").returncode != 0
            assert len(demo.owned(demo.read_state(tmp_path))) == 3
            with db.connect(db_path) as conn:
                run = conn.exec_driver_sql("SELECT id,checkpoint_json,state FROM demo_run").one()
                assert run.state == "paused"
                assert conn.exec_driver_sql("SELECT count(*) FROM core_user").scalar() == 7
            accounts = (tmp_path / "demo-accounts.txt").read_bytes()
            if not attempt:
                uid = run.id
                original = accounts
                db.write(
                    db_path,
                    lambda c: c.exec_driver_sql(
                        "UPDATE demo_run SET checkpoint_json=?", (json.dumps({"seq": 4}),)
                    ),
                )
                feed = next(p for p in children if "aimi.feed" in p.cmdline())
                # Signal only the feed child in this disposable instance.
                for proc in feed.children(recursive=True):
                    proc.terminate()
                if feed.is_running():
                    feed.terminate()
            else:
                assert run.id == uid and json.loads(run.checkpoint_json) == {"seq": 4}
                assert accounts == original
            result = cli("stop")
            assert result.returncode == 0, result.stderr
            assert all(not p.is_running() for p in processes)
            assert not demo.ready(number)
            assert not list(tmp_path.glob("*.pulse"))
    finally:
        demo.stop(tmp_path)
