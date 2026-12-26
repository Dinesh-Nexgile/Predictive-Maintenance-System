import sys
import time
from importlib import import_module
from pathlib import Path

from filelock import FileLock, Timeout

from aimi.core import db, logs
from aimi.core.clock import now_ms
from aimi.core.errors import Problem
from aimi.pm.condition import handler
from aimi.pm.ledger import batch_handler
from aimi.pm.reports import report_handler

from .queue import Worker, cleanup


def run(home: Path, stop: Path):
    logs.configure(home / "logs", "worker")
    # Load the required trend estimator before the first readiness pulse. A cold
    # SciPy import would otherwise consume the first batch's processing budget.
    import_module("scipy.stats")
    worker = Worker(home / "aimi.db")
    worker.register("pm.batch", batch_handler(worker.path))
    worker.register("pm.report", report_handler(worker.path))
    worker.register("pm.reassess_component", handler(worker.path))
    lock = FileLock(str(home / "worker.lock"), timeout=0)
    pulse = home / "worker.pulse"
    next_cleanup = 0
    try:
        while not stop.exists():
            try:
                with lock:
                    if now_ms() >= next_cleanup:
                        db.write(worker.path, lambda conn: cleanup(conn, now_ms()))
                        next_cleanup = now_ms() + 60_000
                    pulse.touch()
                    worked = worker.once()
                if not worked:
                    time.sleep(0.25)
            except Timeout:
                time.sleep(0.2)
            except Problem as exc:
                logs.event("worker.unavailable", result=exc.code, level="error")
                time.sleep(1)
    finally:
        pulse.unlink(missing_ok=True)


if __name__ == "__main__":
    run(Path(sys.argv[1]), Path(sys.argv[2]))
