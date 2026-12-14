"""Simultaneous transactions, concurrent insertions and contention."""
import threading
import time
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from common import api_server, book, fixture, http, percentile, query, save

CLIENTS = 50


def burst(calls):
    """Start all calls at the same moment. Returns [(status, body, seconds)]."""
    gate = threading.Barrier(len(calls))

    def run(call):
        gate.wait()
        t = time.perf_counter()
        status, body = call()
        return status, body, time.perf_counter() - t

    with ThreadPoolExecutor(len(calls)) as pool:
        return list(pool.map(run, calls))


def double_booked(fx):
    """Seats that appear in more than one booking."""
    return query("SELECT seat_id FROM booking_seats WHERE session_id = %s "
                 "GROUP BY seat_id HAVING count(*) > 1", (fx["session"],))


def count(table, fx):
    return query(f"SELECT count(*) FROM {table} WHERE session_id = %s", (fx["session"],))[0][0]


def same_seat():
    with fixture(1) as fx:
        res = burst([lambda: book(fx, fx["seats"]) for _ in range(CLIENTS)])
        codes = Counter(r[0] for r in res)
        ok = codes[200] == 1 and codes[409] == CLIENTS - 1 and not double_booked(fx)
        return ok, codes, res


def distinct_seats():
    with fixture(CLIENTS) as fx:
        res = burst([lambda s=s: book(fx, [s]) for s in fx["seats"]])
        codes = Counter(r[0] for r in res)
        ok = codes[200] == CLIENTS and count("bookings", fx) == CLIENTS and not double_booked(fx)
        return ok, codes, res


def overlapping_groups():
    """Client i wants seats i, i+1, i+2: a booking must be complete or absent."""
    with fixture(12) as fx:
        s = fx["seats"]
        res = burst([lambda i=i: book(fx, [s[(i + k) % 12] for k in range(3)])
                     for i in range(CLIENTS)])
        codes = Counter(r[0] for r in res)
        partial = query("SELECT booking_id FROM booking_seats WHERE session_id = %s "
                        "GROUP BY booking_id HAVING count(*) <> 3", (fx["session"],))
        ok = (codes[200] >= 1 and codes[200] + codes[409] == CLIENTS and not partial
              and count("bookings", fx) == codes[200] and not double_booked(fx))
        return ok, codes, res


def parallel_same_key():
    """The same request sent many times at once must create ONE booking."""
    with fixture(1) as fx:
        key = uuid.uuid4()
        res = burst([lambda: book(fx, fx["seats"], key) for _ in range(20)])
        codes = Counter(r[0] for r in res)
        ids = {r[1].get("booking_id") for r in res if r[0] == 200}
        return codes[200] == 20 and len(ids) == 1 and count("bookings", fx) == 1, codes, res


def parallel_payment(same_key):
    with fixture(1) as fx:
        status, b = book(fx, fx["seats"])
        assert status == 200, b
        bid, key = b["booking_id"], uuid.uuid4()
        res = burst([lambda: http("POST", f"/bookings/{bid}/pay",
                                  key=key if same_key else uuid.uuid4()) for _ in range(20)])
        codes = Counter(r[0] for r in res)
        paid = query("SELECT count(*) FROM payments WHERE booking_id = %s", (bid,))[0][0]
        ok = paid == 1 and (codes[200] == 20 if same_key else codes[200] == 1 and codes[409] == 19)
        return ok, codes, res


def payment_key_shared_across_bookings():
    with fixture(2) as fx:
        bookings = [book(fx, [seat])[1]["booking_id"] for seat in fx["seats"]]
        key = uuid.uuid4()
        res = burst([lambda bid=bid: http("POST", f"/bookings/{bid}/pay", key=key)
                     for bid in bookings])
        codes = Counter(r[0] for r in res)
        paid = query("SELECT booking_id FROM payments WHERE idempotency_key = %s", (key,))
        winner = next((bid for bid, result in zip(bookings, res) if result[0] == 200), None)
        return codes == {200: 1, 409: 1} and len(paid) == 1 and str(paid[0][0]) == winner, codes, res


TESTS = [
    ("50 clients, same seat", "1x200, 49x409", same_seat),
    ("50 inserts, different seats", "50x200", distinct_seats),
    ("50 overlapping 3-seat bookings", "no partial or double booking", overlapping_groups),
    ("20 parallel requests, same key", "20x200, one booking", parallel_same_key),
    ("20 parallel payments, same key", "20x200, one payment", lambda: parallel_payment(True)),
    ("20 parallel payments, different keys", "1x200, 19x409", lambda: parallel_payment(False)),
    ("Two bookings racing to use one payment key", "1x200, 1x409", payment_key_shared_across_bookings),
]


def main():
    rows, data = [], []
    with api_server():
        for name, expected, fn in TESTS:
            before = http("GET", "/__metrics")[1]
            try:
                ok, codes, res = fn()
            except Exception as e:
                ok, codes, res = False, {"error": repr(e)}, []
            after = http("GET", "/__metrics")[1]
            lat = [r[2] * 1000 for r in res]
            retries = after.get("retries", 0) - before.get("retries", 0)
            verdict = "PASS" if ok else "FAIL"
            got = ", ".join(f"{k}: {v}" for k, v in sorted(codes.items(), key=str))
            rows.append([name, expected, got, retries,
                         f"{percentile(lat, 50):.0f}", f"{percentile(lat, 95):.0f}", verdict])
            data.append({"test": name, "result": verdict, "codes": dict(codes),
                         "retries": retries, "latency_ms": lat})
            print(f"{verdict}  {name}  [{got}]  retries={retries}")
    save("concurrency", "Concurrency test results",
         ["Test", "Expected", "HTTP codes", "Retries", "p50 ms", "p95 ms", "Result"], rows, data)
    return all(d["result"] == "PASS" for d in data)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
