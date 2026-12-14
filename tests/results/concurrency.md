# Concurrency test results

Run at: 2026-12-14 17:48

| Test | Expected | HTTP codes | Retries | p50 ms | p95 ms | Result |
|---|---|---|---|---|---|---|
| 50 clients, same seat | 1x200, 49x409 | 200: 1, 409: 49 | 0 | 2270 | 3159 | PASS |
| 50 inserts, different seats | 50x200 | 200: 50 | 0 | 2563 | 4356 | PASS |
| 50 overlapping 3-seat bookings | no partial or double booking | 200: 3, 409: 47 | 5 | 3594 | 9863 | PASS |
| 20 parallel requests, same key | 20x200, one booking | 200: 20 | 0 | 1060 | 1176 | PASS |
| 20 parallel payments, same key | 20x200, one payment | 200: 20 | 9 | 2261 | 4007 | PASS |
| 20 parallel payments, different keys | 1x200, 19x409 | 200: 1, 409: 19 | 0 | 996 | 1051 | PASS |
