"""Kill a CockroachDB node while the application is serving requests.

    python tests/failure_test.py                 # roach1, roach2, roach3 in turn
    python tests/failure_test.py --nodes roach2
"""
import argparse
import itertools
import subprocess
import threading
import time
import uuid

from common import ROOT, api_server, book, fixture, http, percentile, query, save

WORKERS = 5
PAUSE = 0.2            # seconds between requests of one worker
CLIENT_ATTEMPTS = 4    # the client repeats a failed request with the SAME key


def compose(*args):
    subprocess.run(["docker", "compose", *args], cwd=ROOT, check=True, capture_output=True)


def wait_for_replication(timeout=180):
    """Wait until every range has 3 voting replicas before killing a node."""
    sql = ("SELECT count(*) FROM crdb_internal.ranges_no_leases "
           "WHERE array_length(voting_replicas, 1) < 3")
    end = time.time() + timeout
    while time.time() < end:
        try:
            if query(sql)[0][0] == 0:
                return True
        except Exception as e:
            print("  replication check not possible:", e)
            return False
        time.sleep(3)
    print("  warning: some ranges are still under-replicated")
    return False


def run_scenario(node, before, down, after):
    total = before + down + after
    # enough seats so that no request fails only because the session is sold out
    n_seats = int(WORKERS / PAUSE * total) + 100
    with fixture(n_seats) as fx:
        seats = iter(fx["seats"])
        lock, stop = threading.Lock(), threading.Event()
        log, events = [], {}
        start = time.monotonic()

        def worker():
            while not stop.is_set():
                with lock:
                    seat = next(seats, None)
                if seat is None:
                    return
                key, begun = uuid.uuid4(), time.monotonic()
                for attempt in range(1, CLIENT_ATTEMPTS + 1):
                    status, body = book(fx, [seat], key, timeout=45)
                    if status not in (0, 500, 503):
                        break
                    time.sleep(0.5)
                log.append({"start": begun - start, "end": time.monotonic() - start,
                            "status": status, "attempts": attempt, "seat": seat,
                            "booking_id": body.get("booking_id"),
                            "error": None if status == 200 else str(body.get("detail"))[:200]})
                time.sleep(PAUSE)

        m0 = http("GET", "/__metrics")[1]
        threads = [threading.Thread(target=worker) for _ in range(WORKERS)]
        for t in threads:
            t.start()
        try:
            time.sleep(before)
            print(f"  killing {node}")
            events["kill"] = time.monotonic() - start
            compose("kill", node)          # crash, not a graceful shutdown
            events["killed"] = time.monotonic() - start
            time.sleep(down)
            print(f"  starting {node}")
            events["restart"] = time.monotonic() - start
            compose("start", node)
            time.sleep(after)
        finally:
            stop.set()
            compose("start", node)         # never leave a node down
            for t in threads:
                t.join()
            events["finished"] = time.monotonic() - start
        m1 = http("GET", "/__metrics")[1]

        saved = {str(r[0]) for r in query(
            "SELECT booking_id FROM bookings WHERE session_id = %s", (fx["session"],))}
        dup = query("SELECT seat_id FROM booking_seats WHERE session_id = %s "
                    "GROUP BY seat_id HAVING count(*) > 1", (fx["session"],))

    ok = [r for r in log if r["status"] == 200]
    acked = {r["booking_id"] for r in ok}
    lost = acked - saved
    kill = events["kill"]
    # Longest period without a successful response while the node was confirmed down.
    marks = [events["killed"]] + sorted(
        r["end"] for r in ok if events["killed"] < r["end"] < events["restart"])
    marks.append(events["restart"])
    outage = max(b - a for a, b in zip(marks, marks[1:]))
    # first success of a request that STARTED after the node was dead
    fresh = [r["end"] for r in ok
             if events["killed"] <= r["start"] <= r["end"] < events["restart"]]
    recovery = min(fresh) - events["killed"] if fresh else None

    phases = {}
    for name, lo, hi in (("before", 0, kill), ("node down", events["killed"], events["restart"]),
                         ("after restart", events["restart"], events["finished"])):
        part = [r for r in log if lo <= r["start"] < hi]
        good = [r for r in part if r["status"] == 200]
        completed = sum(lo <= r["end"] < hi for r in ok)
        phases[name] = {
            "requests": len(part),
            "success_pct": round(100 * len(good) / len(part), 2) if part else None,
            "successes_per_s": round(completed / (hi - lo), 2),
            "needed_client_retry": sum(r["attempts"] > 1 for r in good),
            "p50_ms": round(1000 * percentile([r["end"] - r["start"] for r in part], 50)),
            "p95_ms": round(1000 * percentile([r["end"] - r["start"] for r in part], 95)),
            "max_ms": round(1000 * max((r["end"] - r["start"] for r in part), default=0)),
        }
    return {
        "node": node, "requests": len(log), "succeeded": len(ok), "failed": len(log) - len(ok),
        "success_pct": round(100 * len(ok) / len(log), 2) if log else 0,
        "recovery_s": None if recovery is None else round(recovery, 2),
        "longest_gap_s": round(outage, 2),
        "lost_bookings": len(lost), "double_booked_seats": len(dup),
        "unacknowledged_bookings": len(saved - acked),
        "app_retries": m1.get("retries", 0) - m0.get("retries", 0),
        "app_gave_up": m1.get("gave_up", 0) - m0.get("gave_up", 0),
        "phases": phases, "events": events, "log": log,
    }


def main():
    ap = argparse.ArgumentParser()
    nodes = ["roach1", "roach2", "roach3"]
    ap.add_argument("--nodes", nargs="+", choices=nodes, default=nodes)
    ap.add_argument("--before", type=int, default=15)
    ap.add_argument("--down", type=int, default=30)
    ap.add_argument("--after", type=int, default=20)
    a = ap.parse_args()
    if min(a.before, a.down, a.after) <= 0:
        ap.error("phase durations must be positive")

    results = []
    with api_server():
        for node in a.nodes:
            print(f"Scenario: {node} fails")
            if not wait_for_replication():
                raise SystemExit("Cannot verify three voting replicas. Restore the cluster before testing.")
            r = run_scenario(node, a.before, a.down, a.after)
            r["passed"] = (r["failed"] == r["unacknowledged_bookings"] == 0
                           and r["lost_bookings"] == 0 and r["double_booked_seats"] == 0
                           and r["recovery_s"] is not None)
            results.append(r)
            print("  " + ", ".join(f"{k}={r[k]}" for k in (
                "requests", "failed", "success_pct", "recovery_s", "longest_gap_s",
                "lost_bookings", "double_booked_seats", "app_retries", "passed")))

    keys = ["node", "requests", "failed", "success_pct", "recovery_s", "longest_gap_s",
            "app_retries", "lost_bookings", "double_booked_seats", "passed"]
    save("node_failure", "Node failure test results", keys,
         [[r[k] for k in keys] for r in results], results)
    phase_rows = [[r["node"], p, *v.values()] for r in results for p, v in r["phases"].items()]
    save("node_failure_phases", "Before / during / after each failure",
         ["node", "phase", "requests", "success %", "success/s", "client retries",
          "p50 ms", "p95 ms", "max ms"],
         phase_rows, [{"node": r["node"], **r["phases"]} for r in results])
    return all(r["passed"] for r in results)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
