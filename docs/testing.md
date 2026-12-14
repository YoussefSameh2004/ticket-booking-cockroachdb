# Reliability and performance testing

The reliability suite starts the FastAPI application with a test-only counter for
transaction callback re-executions. It sends HTTP requests through the same
Psycopg and HAProxy path used by the Compose service. Its SQL assertions check
the actual rows written. See the [test commands](../tests/README.md).

| Test | Pass condition |
|---|---|
| 50 clients racing for one seat | One booking, 49 HTTP 409 conflicts |
| 50 concurrent inserts | All 50 bookings stored |
| Overlapping three-seat bookings | No partial bookings or double allocation |
| Concurrent booking or payment replays | One stored operation and one stable ID |
| Concurrent payment with different keys | One successful payment for the booking |
| Two bookings racing with the same payment key | One payment and one HTTP 409 conflict |
| Real serialization conflict | Transaction retries and both updates persist |
| Injected serialization or connection errors | Retry succeeds after transient errors and stops after six attempts on persistent errors |
| Hold expiry, takeover, and rollback | No partial allocation, expired booking status reconciled, and remaining seats released |
| Lost SQL node during booking traffic | Fresh booking acknowledged before restart, every logical request succeeds, and SQL records match the acknowledgments |

Failure traffic uses five clients. A logical request can retry transport errors,
HTTP 500 or HTTP 503 with the same key up to four attempts. Recovery time starts
when the kill command completes and ends at the first successful response to a
request that both started and finished while the node was down. Phase latency and
success rate group requests by when they start. Phase throughput counts
successful responses completed within each phase. Requests starting during the
kill command contribute to overall totals. Reported application retries count
callback re-executions and exclude attempts that fail before reaching the callback.

## Evidence

- The final integration run is in
  [concurrency](../benchmarks/results/concurrency.md),
  [retry and idempotency](../benchmarks/results/retry_idempotency.md),
  [node failure](../benchmarks/results/node_failure.md), and
  [failure phases](../benchmarks/results/node_failure_phases.md).
- The Compose API benchmark covers list latency, parallel unique writes, seat
  contention, and per-node SQL and replica counters. See the
  [summary](../benchmarks/results/performance.md) and
  [raw results](../benchmarks/results/performance.json).
- [The earlier test results](../tests/results/) preserve the baseline that
  exposed stale PENDING bookings and idempotency keys accepted with changed
  inputs. The final run verifies those cases again after the fixes.

The fixed-size benchmark uses one session per batch. Reads return 100 rows.
The p95 and p99 values include network and pool waits from the client
perspective. The pool allows ten connections, so higher client counts can queue.
All services run on one host and the failure tests take down one database node at
a time. HAProxy and host failure are outside the test matrix.
