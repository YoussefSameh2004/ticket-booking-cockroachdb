# Reliability and fault tolerance tests

Each test creates its own venue, seats and session and deletes them at the end.
Use a local lab cluster with the ticketing schema loaded, an active environment
with [the app dependencies](../app/requirements.txt), and a free port 8765. The
suite starts an instrumented copy of the real API. See the
[main README](../README.md) for cluster setup and the separate load benchmark.

Run from the repository root. Set `TEST_RESULTS_DIR` to keep a rerun separate from
the earlier committed results in `tests/results`.

```sh
export TEST_RESULTS_DIR=benchmarks/runs/reliability
python tests/run_all.py
python tests/test_concurrency.py
python tests/test_retry_idempotency.py
python tests/failure_test.py --nodes roach2 --down 30
```

In PowerShell, use `$env:TEST_RESULTS_DIR = 'benchmarks/runs/reliability'`.

| File | Purpose |
|---|---|
| `common.py` | Fixture data, HTTP client, API lifecycle, and result files |
| `app_runner.py` | Runs the API with test-only retry counters |
| `test_concurrency.py` | Concurrent writes, overlap, duplicate requests, and payment races |
| `test_retry_idempotency.py` | Serialization, dropped connections, replays, rollback, and hold expiry |
| `failure_test.py` | Kills one local CockroachDB node at a time under sustained booking traffic and restarts it |

A test failure exits with a nonzero status. The fault test requires three
voting replicas before each crash. Review the
[test method and final evidence](../docs/testing.md).
