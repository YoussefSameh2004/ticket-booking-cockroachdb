# Performance and node utilization

Run at 2026-12-14T18:33:06+02:00. 3 batches per configuration.

| Scenario | Clients | HTTP codes | Req/s | HTTP 200/s | p50 ms | p95 ms | p99 ms | Verified |
|---|---:|---|---:|---:|---:|---:|---:|:---:|
| list | 1 | 200: 1200 | 232.18 | 232.18 | 4.06 | 6.27 | 7.20 | PASS |
| distinct | 1 | 200: 1200 | 32.34 | 32.34 | 22.49 | 51.79 | 54.48 | PASS |
| list | 5 | 200: 1200 | 426.23 | 426.23 | 11.20 | 16.50 | 26.12 | PASS |
| distinct | 5 | 200: 1200 | 122.5 | 122.5 | 44.12 | 56.79 | 71.22 | PASS |
| list | 10 | 200: 1200 | 503.1 | 503.1 | 19.39 | 26.75 | 42.07 | PASS |
| distinct | 10 | 200: 1200 | 188.57 | 188.57 | 50.41 | 69.36 | 83.73 | PASS |
| list | 20 | 200: 1200 | 480.74 | 480.74 | 39.82 | 58.24 | 67.13 | PASS |
| distinct | 20 | 200: 1200 | 185.16 | 185.16 | 103.21 | 141.88 | 170.13 | PASS |
| hot_seat | 32 | 200: 3, 409: 93 | 147.1 | 4.6 | 122.98 | 272.89 | 295.09 | PASS |

| Node | SQL ID | Query delta | Inserts | Updates | Voting ranges | Leases |
|---|---:|---:|---:|---:|---:|---:|
| roach1 | 1 | 15103 | 2503 | 2502 | 19 | 10 |
| roach2 | 2 | 18513 | 3072 | 3070 | 19 | 3 |
| roach3 | 3 | 24555 | 4130 | 4127 | 19 | 6 |

HTTP 409 is the expected result for losing the hot-seat race.
Throughput divides total completions by the sum of timed batch durations.
Percentiles use nearest rank across pooled client latency samples.
SQL deltas use each node's user-SQL counters around each batch. They can include
background API health checks. Fixture setup, verification, and cleanup run outside these windows.
All-node SQL and voting replica checks passed: True.
