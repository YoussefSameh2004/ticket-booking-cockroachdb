"""Transaction retries (app/db.py) and idempotency behaviour (app/main.py).

PASS / FAIL = a required behaviour. FINDING = a weakness to report to the team.
"""
import sys
import threading
import uuid

import psycopg
from psycopg.errors import SerializationFailure

from common import (DB_URL, ROOT, api_server, book, db, fixture, http, query, save)

sys.path.insert(0, str(ROOT / "app"))
import os                      # noqa: E402
os.environ["DB_URL"] = DB_URL
from db import pool, run_tx    # noqa: E402  (the team's real retry function)


def real_serialization_conflict():
    """Two transactions read the same row and then both update it."""
    with db() as c:
        c.execute("DROP TABLE IF EXISTS retry_probe")
        c.execute("CREATE TABLE retry_probe (id INT PRIMARY KEY, n INT NOT NULL)")
        c.execute("INSERT INTO retry_probe VALUES (1, 0)")
    gate = threading.Barrier(2)
    attempts, errors = [0, 0], []

    def worker(i):
        def tx(c):
            attempts[i] += 1
            n = c.execute("SELECT n FROM retry_probe WHERE id = 1").fetchone()[0]
            if attempts[i] == 1:
                gate.wait(timeout=10)   # both have read before either writes
            c.execute("UPDATE retry_probe SET n = %s WHERE id = 1", (n + 1,))
        try:
            run_tx(tx)
        except Exception as e:
            errors.append(repr(e))

    threads = [threading.Thread(target=worker, args=(i,)) for i in (0, 1)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    final = query("SELECT n FROM retry_probe WHERE id = 1")[0][0]
    with db() as c:
        c.execute("DROP TABLE retry_probe")
    ok = final == 2 and sum(attempts) >= 3 and not errors
    return ok, f"final value {final}, attempts {sum(attempts)}, errors {len(errors)}"


def injected(error, failures):
    """run_tx with a function that raises `error` the first `failures` times."""
    calls = 0

    def tx(c):
        nonlocal calls
        calls += 1
        if calls <= failures:
            raise error("injected by test")
        return c.execute("SELECT 1").fetchone()[0]

    try:
        return run_tx(tx), calls
    except RuntimeError:
        return "gave up", calls


def retry_40001():
    r = injected(SerializationFailure, 3)
    return r == (1, 4), f"result {r[0]} after {r[1]} attempts"


def retry_dropped_connection():
    r = injected(psycopg.OperationalError, 2)
    return r == (1, 3), f"result {r[0]} after {r[1]} attempts"


def retry_limit():
    r = injected(SerializationFailure, 100)
    return r == ("gave up", 6), f"{r[0]} after {r[1]} attempts"


def replay_booking_and_payment():
    with fixture(1) as fx:
        key, pkey = uuid.uuid4(), uuid.uuid4()
        a, b = book(fx, fx["seats"], key), book(fx, fx["seats"], key)
        bid = a[1]["booking_id"]
        p1 = http("POST", f"/bookings/{bid}/pay", key=pkey)
        p2 = http("POST", f"/bookings/{bid}/pay", key=pkey)
        ok = (a[0] == b[0] == p1[0] == p2[0] == 200 and b[1]["booking_id"] == bid
              and b[1]["replayed"] and p2[1]["replayed"]
              and p1[1]["payment_id"] == p2[1]["payment_id"])
        return ok, f"booking {a[0]}/{b[0]}, payment {p1[0]}/{p2[0]}, second ones replayed"


def failed_request_leaves_nothing():
    """A 409 must roll back, so the same key can be used again."""
    with fixture(2) as fx:
        s1, s2 = fx["seats"]
        book(fx, [s1])
        key = uuid.uuid4()
        a = book(fx, [s1, s2], key)
        status = query("SELECT status FROM event_seat_inventory WHERE session_id = %s "
                       "AND seat_id = %s", (fx["session"], s2))[0][0]
        b = book(fx, [s2], key)
        return (a[0] == 409 and status == "AVAILABLE" and b[0] == 200,
                f"first {a[0]}, free seat stayed {status}, retry {b[0]}")


def expire(fx):
    with db() as c:
        c.execute("UPDATE event_seat_inventory SET hold_expires_at = now() - INTERVAL '1 minute' "
                  "WHERE session_id = %s AND status = 'HELD'", (fx["session"],))


def expired_hold():
    with fixture(1) as fx:
        bid = book(fx, fx["seats"])[1]["booking_id"]
        expire(fx)
        pay = http("POST", f"/bookings/{bid}/pay", key=uuid.uuid4())
        http("POST", "/admin/expire-holds")
        state = http("GET", f"/bookings/{bid}")[1]["status"]
        again = book(fx, fx["seats"])
        return (pay[0] == 409 and state == "EXPIRED" and again[0] == 200,
                f"pay {pay[0]}, booking {state}, seat rebooked {again[0]}")


def same_key_other_seats():
    with fixture(2) as fx:
        key = uuid.uuid4()
        book(fx, [fx["seats"][0]], key)
        r = book(fx, [fx["seats"][1]], key)
        return r[0] in (409, 422), f"same key with different seats returned {r[0]}"


def payment_key_other_booking():
    with fixture(2) as fx:
        b1 = book(fx, [fx["seats"][0]])[1]["booking_id"]
        b2 = book(fx, [fx["seats"][1]])[1]["booking_id"]
        key = uuid.uuid4()
        http("POST", f"/bookings/{b1}/pay", key=key)
        r = http("POST", f"/bookings/{b2}/pay", key=key)
        state = http("GET", f"/bookings/{b2}")[1]["status"]
        return (r[0] in (409, 422),
                f"reusing booking 1's key on booking 2 returned {r[0]}; booking 2 is {state}")


def taken_over_hold():
    with fixture(2) as fx:
        old = book(fx, fx["seats"])[1]["booking_id"]
        expire(fx)
        takeover = book(fx, fx["seats"][:1])
        state = http("GET", f"/bookings/{old}")[1]["status"]
        free = query("SELECT status FROM event_seat_inventory WHERE session_id = %s "
                     "AND seat_id = %s", (fx["session"], fx["seats"][1]))[0][0]
        return (takeover[0] == 200 and state == "EXPIRED" and free == "AVAILABLE",
                f"takeover {takeover[0]}, old booking {state}, remaining seat {free}")


REQUIRED = [
    ("Real 40001 conflict is retried", real_serialization_conflict),
    ("run_tx retries SerializationFailure", retry_40001),
    ("run_tx retries a dropped connection", retry_dropped_connection),
    ("run_tx stops after 6 attempts", retry_limit),
    ("Repeated booking and payment are replayed", replay_booking_and_payment),
    ("Failed booking is fully rolled back", failed_request_leaves_nothing),
    ("Expired hold cannot be paid and is released", expired_hold),
    ("Booking key reused with other data is rejected", same_key_other_seats),
    ("Payment key reused on another booking is rejected", payment_key_other_booking),
    ("Booking that lost its hold becomes EXPIRED", taken_over_hold),
]


def main():
    rows, data = [], []
    with api_server():
        for name, fn in REQUIRED:
            try:
                ok, detail = fn()
            except Exception as e:
                ok, detail = False, repr(e)
            verdict = "PASS" if ok else "FAIL"
            rows.append([name, detail, verdict])
            data.append({"test": name, "result": verdict, "detail": detail})
            print(f"{verdict:8}{name}: {detail}")
    pool.close()
    save("retry_idempotency", "Retry and idempotency test results",
         ["Test", "Observed", "Result"], rows, data)
    return not any(d["result"] == "FAIL" for d in data)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
