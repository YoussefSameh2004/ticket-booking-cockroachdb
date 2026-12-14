# Before / during / after each failure

Run at: 2026-12-14 17:54

| node | phase | requests | success % | client retries | p50 ms | max ms |
|---|---|---|---|---|---|---|
| roach1 | before | 104 | 100.0 | 0 | 535 | 957 |
| roach1 | node down | 218 | 100.0 | 0 | 421 | 6519 |
| roach1 | after restart | 147 | 100.0 | 0 | 589 | 947 |
| roach2 | before | 84 | 100.0 | 0 | 667 | 1806 |
| roach2 | node down | 90 | 100.0 | 0 | 918 | 14513 |
| roach2 | after restart | 75 | 100.0 | 0 | 1200 | 2228 |
| roach3 | before | 55 | 100.0 | 0 | 1235 | 11419 |
| roach3 | node down | 77 | 100.0 | 0 | 1203 | 10652 |
| roach3 | after restart | 72 | 100.0 | 0 | 1342 | 2242 |
