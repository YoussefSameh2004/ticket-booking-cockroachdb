"""Shared helpers for the reliability tests (Member 4).

Nothing in app/, schema/ or the cluster files is modified. Every test creates its
own venue, seats and session, and deletes them afterwards, so the seed data stays
as it is.
"""
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parent.parent
RESULTS = Path(os.getenv("TEST_RESULTS_DIR", str(ROOT / "tests" / "results")))
DB_URL = os.getenv("DB_URL", "postgresql://root@localhost:26257/ticketing?sslmode=disable")
API_PORT = int(os.getenv("TEST_API_PORT", "8765"))
API = f"http://127.0.0.1:{API_PORT}"


def db():
    return psycopg.connect(DB_URL, autocommit=True, connect_timeout=10)


def query(sql, params=None):
    with db() as c:
        return c.execute(sql, params).fetchall()


def http(method, path, body=None, key=None, timeout=60, *, base_url=API):
    """Return (status_code, json_body). Status 0 means no response at all."""
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Idempotency-Key"] = str(key)
    req = urllib.request.Request(base_url + path, method=method, headers=headers,
                                 data=json.dumps(body).encode() if body else None)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        raw = e.read().decode(errors="replace")
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, {"detail": raw}
    except Exception as e:  # timeout, connection refused, ...
        return 0, {"detail": repr(e)}


def book(fx, seat_ids, key=None, user=None, timeout=60, *, base_url=API):
    body = {"user_id": user or fx["user"], "session_id": fx["session"], "seat_ids": seat_ids}
    return http("POST", "/bookings", body, key or uuid.uuid4(), timeout, base_url=base_url)


@contextmanager
def api_server():
    """Start the real application (through app_runner.py) and stop it at the end."""
    if http("GET", "/__metrics", timeout=2)[0] != 0:
        raise SystemExit(f"Port {API_PORT} is already in use. Set TEST_API_PORT.")
    RESULTS.mkdir(parents=True, exist_ok=True)
    log = open(RESULTS / "app_server.log", "a", encoding="utf-8")
    proc = subprocess.Popen([sys.executable, str(Path(__file__).parent / "app_runner.py")],
                            stdout=log, stderr=subprocess.STDOUT)
    try:
        for _ in range(60):
            if http("GET", "/health", timeout=5)[0] == 200:
                break
            if proc.poll() is not None:
                raise SystemExit("The app exited. See tests/results/app_server.log")
            time.sleep(0.5)
        else:
            raise SystemExit("The app cannot reach the database. Is the cluster running?")
        yield
    finally:
        proc.terminate()
        proc.wait(timeout=10)
        log.close()


@contextmanager
def fixture(n_seats):
    """A private venue + session with n_seats available seats."""
    fx = {k: str(uuid.uuid4()) for k in ("venue", "event", "session", "org", "user")}
    with db() as c, c.transaction():
        for uid, role in ((fx["org"], "ORGANIZER"), (fx["user"], "CUSTOMER")):
            c.execute("INSERT INTO users (user_id, full_name, email, password_hash, role) "
                      "VALUES (%s, 'Test user', %s, 'x', %s)", (uid, f"{uid}@test.local", role))
        c.execute("INSERT INTO venues (venue_id, name, address, city) "
                  "VALUES (%s, 'Test venue', 'test', 'test')", (fx["venue"],))
        c.execute("INSERT INTO venue_seats (venue_id, section, row_label, seat_number, seat_label) "
                  "SELECT %s::UUID, 'T', 'T', n, 'T' || n::TEXT "
                  "FROM generate_series(1, %s::INT) AS g(n)", (fx["venue"], n_seats))
        c.execute("INSERT INTO events (event_id, organizer_id, title, category, status) "
                  "VALUES (%s, %s, 'Reliability test', 'TEST', 'PUBLISHED')", (fx["event"], fx["org"]))
        c.execute("INSERT INTO event_sessions (session_id, event_id, venue_id, starts_at, ends_at) "
                  "VALUES (%s, %s, %s, now() + INTERVAL '30 days', now() + INTERVAL '31 days')",
                  (fx["session"], fx["event"], fx["venue"]))
        c.execute("INSERT INTO event_seat_inventory (session_id, seat_id, venue_id, ticket_price) "
                  "SELECT %s::UUID, seat_id, venue_id, 100 FROM venue_seats WHERE venue_id = %s",
                  (fx["session"], fx["venue"]))
    fx["seats"] = [str(r[0]) for r in query(
        "SELECT seat_id FROM venue_seats WHERE venue_id = %s ORDER BY seat_number", (fx["venue"],))]
    try:
        yield fx
    finally:
        cleanup(fx)


def cleanup(fx):
    s = fx["session"]
    statements = [
        ("DELETE FROM payments WHERE booking_id IN "
         "(SELECT booking_id FROM bookings WHERE session_id = %s)", s),
        ("DELETE FROM booking_seats WHERE session_id = %s", s),
        ("DELETE FROM event_seat_inventory WHERE session_id = %s", s),
        ("DELETE FROM bookings WHERE session_id = %s", s),
        ("DELETE FROM event_sessions WHERE session_id = %s", s),
        ("DELETE FROM events WHERE event_id = %s", fx["event"]),
        ("DELETE FROM venue_seats WHERE venue_id = %s", fx["venue"]),
        ("DELETE FROM venues WHERE venue_id = %s", fx["venue"]),
        ("DELETE FROM users WHERE user_id = %s", fx["user"]),
        ("DELETE FROM users WHERE user_id = %s", fx["org"]),
    ]
    try:
        with db() as c:
            for sql, p in statements:
                c.execute(sql, (p,))
    except psycopg.Error as e:
        print("warning: cleanup failed:", e)


def percentile(values, p):
    if not values:
        return 0.0
    v = sorted(values)
    return v[min(len(v) - 1, int(round(p / 100 * (len(v) - 1))))]


def save(name, title, header, rows, data):
    """Write results/<name>.json and a Markdown table results/<name>.md."""
    RESULTS.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().astimezone().isoformat(timespec="seconds")
    (RESULTS / f"{name}.json").write_text(
        json.dumps({"run_at": stamp, "data": data}, indent=2, default=str), encoding="utf-8")
    lines = [f"# {title}", "", f"Run at: {stamp}", "",
             "| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(str(x).replace("|", "/") for x in r) + " |" for r in rows]
    (RESULTS / f"{name}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
