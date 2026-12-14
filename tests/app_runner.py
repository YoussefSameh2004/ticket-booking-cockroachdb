"""Runs the unchanged application and counts how often each transaction is retried.

It wraps db.run_tx in memory BEFORE main.py imports it, and adds one extra
endpoint, /__metrics, that only exists when the app is started by the tests.
"""
import os
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))

import uvicorn  # noqa: E402
import db       # noqa: E402

stats = {"transactions": 0, "retried_transactions": 0, "retries": 0, "gave_up": 0}
lock = threading.Lock()
original_run_tx = db.run_tx


def counting_run_tx(fn, *args, **kwargs):
    attempts = 0

    def counted(conn):
        nonlocal attempts
        attempts += 1
        return fn(conn)

    try:
        return original_run_tx(counted, *args, **kwargs)
    except RuntimeError:
        with lock:
            stats["gave_up"] += 1
        raise
    finally:
        with lock:
            stats["transactions"] += 1
            if attempts > 1:
                stats["retried_transactions"] += 1
                stats["retries"] += attempts - 1


db.run_tx = counting_run_tx
import main  # noqa: E402


@main.app.get("/__metrics")
def metrics():
    with lock:
        return dict(stats)


uvicorn.run(main.app, host="127.0.0.1",
            port=int(os.getenv("TEST_API_PORT", "8765")), log_level="warning")
