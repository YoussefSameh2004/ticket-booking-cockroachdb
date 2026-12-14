# Concurrency test results

Run at: 2026-12-14T18:31:44+02:00

| Test | Expected | HTTP codes | Retries | p50 ms | p95 ms | Result |
|---|---|---|---|---|---|---|
| 50 clients, same seat | 1x200, 49x409 | 200: 1, 409: 49 | 6 | 117 | 161 | PASS |
| 50 inserts, different seats | 50x200 | 200: 50 | 0 | 141 | 215 | PASS |
| 50 overlapping 3-seat bookings | no partial or double booking | 200: 3, 409: 47 | 10 | 178 | 374 | PASS |
| 20 parallel requests, same key | 20x200, one booking | 200: 20 | 0 | 47 | 55 | PASS |
| 20 parallel payments, same key | 20x200, one payment | 200: 20 | 9 | 41 | 121 | PASS |
| 20 parallel payments, different keys | 1x200, 19x409 | 200: 1, 409: 19 | 0 | 35 | 41 | PASS |
| Two bookings racing to use one payment key | 1x200, 1x409 | 200: 1, 409: 1 | 1 | 21 | 98 | PASS |
