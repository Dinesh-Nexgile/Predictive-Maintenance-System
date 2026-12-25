import sys
import time
from pathlib import Path

from aimi.core import db, logs
from aimi.core.clock import now_ms
from aimi.core.errors import Problem

from .queue import Worker, cleanup


def run(home: Path, stop: Path):
    logs.configure(home / "logs", "worker")
    worker = Worker(home / "aimi.db")
    pulse = home / "worker.pulse"
    next_cleanup = 0
    try:
        while not stop.exists():
            try:
                if now_ms() >= next_cleanup:
                    db.write(worker.path, lambda conn: cleanup(conn, now_ms()))
                    next_cleanup = now_ms() + 60_000
                pulse.touch()
                if not worker.once():
                    time.sleep(0.5)
            except Problem as exc:
                logs.event("worker.unavailable", result=exc.code, level="error")
                time.sleep(1)
    finally:
        pulse.unlink(missing_ok=True)


if __name__ == "__main__":
    run(Path(sys.argv[1]), Path(sys.argv[2]))
