# Before / during / after each failure

Run at: 2026-12-14T18:38:00+02:00

| node | phase | requests | success % | success/s | client retries | p50 ms | p95 ms | max ms |
|---|---|---|---|---|---|---|---|---|
| roach1 | before | 325 | 100.0 | 21.66 | 0 | 33 | 39 | 43 |
| roach1 | node down | 514 | 100.0 | 17.27 | 0 | 27 | 30 | 37 |
| roach1 | after restart | 440 | 100.0 | 21.52 | 0 | 31 | 35 | 57 |
| roach2 | before | 325 | 100.0 | 21.66 | 0 | 33 | 39 | 51 |
| roach2 | node down | 483 | 100.0 | 16.27 | 0 | 36 | 44 | 68 |
| roach2 | after restart | 419 | 100.0 | 20.43 | 0 | 44 | 53 | 60 |
| roach3 | before | 310 | 100.0 | 20.66 | 0 | 44 | 55 | 59 |
| roach3 | node down | 466 | 100.0 | 15.67 | 0 | 47 | 53 | 75 |
| roach3 | after restart | 407 | 100.0 | 19.86 | 0 | 46 | 75 | 109 |
