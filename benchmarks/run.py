"""Drive the running FastAPI service and verify its CockroachDB side effects."""

import argparse
import json
import math
import os
import platform
import re
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from threading import Barrier
from urllib.request import urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from common import book, fixture, http, query  # noqa: E402

NODES = {"roach1": 8090, "roach2": 8081, "roach3": 8082}
COUNTERS = ("sql_query_count", "sql_select_count", "sql_insert_count", "sql_update_count")


def metrics():
    snapshot = {}
    for node, port in NODES.items():
        with urlopen(f"http://127.0.0.1:{port}/_status/vars", timeout=5) as response:
            lines = response.read().decode()
        samples = {
            metric: (int(node_id), int(value))
            for metric, node_id, value in re.findall(
                r'^([a-z_]+)\{node_id="(\d+)"\} (\d+)$', lines, flags=re.MULTILINE
            )
        }
        snapshot[node] = {"node_id": samples["sql_query_count"][0],
                          **{metric: samples[metric][1] for metric in COUNTERS}}
    return snapshot


def replica_layout():
    rows = query(
        "SELECT DISTINCT range_id, lease_holder, voting_replicas "
        "FROM [SHOW RANGES FROM DATABASE ticketing WITH DETAILS] ORDER BY range_id"
    )
    return [{"range_id": rid, "leaseholder": lease, "voters": voters} for rid, lease, voters in rows]


def run_batch(scenario, workers, size, api):
    n_seats = {"list": 100, "distinct": size, "hot_seat": 1}[scenario]
    with fixture(n_seats) as fx:
        path = f"/sessions/{fx['session']}/seats"

        def request(index):
            started = time.perf_counter()
            if scenario == "list":
                status, body = http("GET", path, timeout=30, base_url=api)
            else:
                seat = fx["seats"][index if scenario == "distinct" else 0]
                status, body = book(fx, [seat], timeout=30, base_url=api)
            return status, body, (time.perf_counter() - started) * 1000

        with ThreadPoolExecutor(max_workers=workers) as pool:
            # Warm the connection pool with reads on this fixture before taking snapshots.
            warm = pool.map(lambda _: http("GET", path, timeout=30, base_url=api)[0],
                            range(2 * workers))
            if any(code != 200 for code in warm):
                raise RuntimeError("Warm-up failed. Check the API, DB_URL, and schema.")
            gate = Barrier(workers + 1)

            def client(worker):
                gate.wait(timeout=30)
                return [(index, *request(index)) for index in range(worker, size, workers)]

            before = metrics()
            clients = [pool.submit(client, worker) for worker in range(workers)]
            started = time.perf_counter()
            gate.wait(timeout=30)
            samples = [sample for job in clients for sample in job.result()]
            elapsed = time.perf_counter() - started
            after = metrics()

        deltas = {node: {metric: after[node][metric] - before[node][metric]
                         for metric in COUNTERS} for node in NODES}
        if any(before[node]["node_id"] != after[node]["node_id"] for node in NODES):
            raise RuntimeError("Node IDs changed during a healthy load batch.")
        if any(value < 0 for node in deltas.values() for value in node.values()):
            raise RuntimeError("A SQL counter reset during a healthy load batch.")

        codes = Counter(status for _, status, _, _ in samples)
        if scenario == "list":
            verified = codes == {200: size} and all(
                isinstance(body, list) and len(body) == 100
                and all(seat["status"] == "AVAILABLE" for seat in body)
                for _, _, body, _ in samples
            )
        else:
            rows = query(
                "SELECT b.booking_id, bs.seat_id, i.booking_id, i.status "
                "FROM bookings b LEFT JOIN booking_seats bs USING (booking_id, session_id) "
                "LEFT JOIN event_seat_inventory i ON i.session_id = b.session_id AND i.seat_id = bs.seat_id "
                "WHERE b.session_id = %s", (fx["session"],)
            )
            expected = {
                (body.get("booking_id"), fx["seats"][index if scenario == "distinct" else 0])
                for index, status, body, _ in samples if status == 200
            }
            stored = {(str(booking), str(seat)) for booking, seat, _, _ in rows}
            expected_codes = {200: size} if scenario == "distinct" else {200: 1, 409: size - 1}
            verified = (
                codes == expected_codes and len(expected) == len(stored) == len(rows) == codes[200]
                and expected == stored and all(booking == owner and state == "HELD"
                                               for booking, _, owner, state in rows)
                and all(body.get("detail") == "One or more seats are not available"
                        for _, status, body, _ in samples if status == 409)
            )

    return {
        "scenario": scenario, "workers": workers, "requests": size, "seconds": elapsed,
        "codes": codes, "verified": verified, "sql_deltas": deltas,
        "latencies_ms_by_code": {
            str(code): [round(ms, 3) for _, status, _, ms in samples if code == status]
            for code in sorted(codes)
        },
        "unexpected_errors": [
            {"code": status, "detail": str(body)[:300]}
            for _, status, body, _ in samples if status not in (200, 409)
        ][:10],
    }


def latency(values):
    ordered = sorted(values)
    return {f"p{p}": ordered[math.ceil(p * len(ordered) / 100) - 1] if ordered else None
            for p in (50, 95, 99)}


def summarize(batches):
    summaries = []
    for scenario, workers in dict.fromkeys((b["scenario"], b["workers"]) for b in batches):
        group = [b for b in batches if (b["scenario"], b["workers"]) == (scenario, workers)]
        total_seconds = sum(b["seconds"] for b in group)
        latencies = {}
        for batch in group:
            for code, values in batch["latencies_ms_by_code"].items():
                latencies.setdefault(code, []).extend(values)
        summaries.append({
            "scenario": scenario, "workers": workers,
            "codes": {code: len(values) for code, values in latencies.items()},
            "requests_per_s": round(sum(b["requests"] for b in group) / total_seconds, 2),
            "successes_per_s": round(len(latencies.get("200", [])) / total_seconds, 2),
            "latency_ms": latency([ms for samples in latencies.values() for ms in samples]),
            "latency_ms_by_code": {code: latency(values) for code, values in latencies.items()},
            "verified": all(b["verified"] for b in group),
        })
    return summaries


def write_results(output, result):
    output.mkdir(parents=True, exist_ok=True)
    (output / "performance.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    lines = [
        "# Performance and node utilization", "",
        f"Run at {result['run_at']}. {result['config']['repeats']} batches per configuration.", "",
        "| Scenario | Clients | HTTP codes | Req/s | HTTP 200/s | p50 ms | p95 ms | p99 ms | Verified |",
        "|---|---:|---|---:|---:|---:|---:|---:|:---:|",
    ]
    for row in result["summary"]:
        codes = ", ".join(f"{code}: {n}" for code, n in sorted(row["codes"].items()))
        pct = [f"{value:.2f}" for value in row["latency_ms"].values()]
        columns = [row["scenario"], row["workers"], codes, row["requests_per_s"],
                   row["successes_per_s"], *pct, "PASS" if row["verified"] else "FAIL"]
        lines.append("| " + " | ".join(map(str, columns)) + " |")
    lines += ["", "| Node | SQL ID | Query delta | Inserts | Updates | Voting ranges | Leases |",
              "|---|---:|---:|---:|---:|---:|---:|"]
    for node, entry in result["nodes"].items():
        columns = [node, entry["node_id"], entry["sql_query_count"], entry["sql_insert_count"],
                   entry["sql_update_count"], entry["voting_ranges"], entry["leases"]]
        lines.append("| " + " | ".join(map(str, columns)) + " |")
    lines += [
        "", "HTTP 409 is the expected result for losing the hot-seat race.",
        "Throughput divides total completions by the sum of timed batch durations.",
        "Percentiles use nearest rank across pooled client latency samples.",
        "SQL deltas use each node's user-SQL counters around each batch. They can include",
        "background API health checks. Fixture setup, verification, and cleanup run outside these windows.",
        f"All-node SQL and voting replica checks passed: {result['all_nodes_used']}.",
    ]
    (output / "performance.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-url", default="http://127.0.0.1:8000")
    parser.add_argument("--workers", type=int, nargs="+", default=[1, 5, 10, 20])
    parser.add_argument("--requests", type=int, default=400, help="Measured requests per list or distinct batch")
    parser.add_argument("--contenders", type=int, default=32)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--output", type=Path, default=Path("benchmarks/runs"))
    args = parser.parse_args()
    if (min(args.workers) < 1 or max(args.workers) > args.requests or args.contenders < 2
            or args.repeats < 1 or len(set(args.workers)) != len(args.workers)):
        parser.error("use unique positive worker counts, at least one request per worker and two contenders")
    api = args.api_url.rstrip("/")
    if http("GET", "/health", timeout=10, base_url=api)[0] != 200:
        parser.error("the booking API is unhealthy")
    result = {
        "run_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "environment": {"cockroach": query("SELECT version()")[0][0],
                        "os": platform.system(), "machine": platform.machine(),
                        "logical_cpus": os.cpu_count(), "client_python": platform.python_version(),
                        "api": api},
        "config": {"workers": args.workers, "requests": args.requests,
                   "contenders": args.contenders, "repeats": args.repeats},
        "batches": [],
    }
    snapshots = metrics()
    for rep in range(1, args.repeats + 1):
        workloads = [(scenario, workers, args.requests) for workers in args.workers
                     for scenario in ("list", "distinct")]
        workloads.append(("hot_seat", args.contenders, args.contenders))
        for scenario, workers, size in workloads:
            batch = run_batch(scenario, workers, size, api)
            batch["repeat"] = rep
            result["batches"].append(batch)
            print(f"{rep}/{args.repeats} {scenario:10} {workers:3} workers | "
                  f"{size / batch['seconds']:7.1f} req/s | {dict(batch['codes'])}", flush=True)
    ranges = replica_layout()
    result["ranges"] = ranges
    result["nodes"] = {}
    for node in NODES:
        node_id = snapshots[node]["node_id"]
        result["nodes"][node] = {
            "node_id": node_id,
            **{metric: sum(b["sql_deltas"][node][metric] for b in result["batches"])
               for metric in COUNTERS},
            "voting_ranges": sum(node_id in row["voters"] for row in ranges),
            "leases": sum(node_id == row["leaseholder"] for row in ranges),
        }
    result["all_nodes_used"] = len({n["node_id"] for n in result["nodes"].values()}) == 3 and bool(ranges) and all(
        node["sql_insert_count"] > 0 and node["sql_update_count"] > 0
        and node["voting_ranges"] == len(ranges) for node in result["nodes"].values()
    )
    result["summary"] = summarize(result["batches"])
    write_results(args.output, result)
    print(f"Results written to {args.output}")
    return result["all_nodes_used"] and all(row["verified"] for row in result["summary"])


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
