# Reliability and fault tolerance tests (Member 4)

These tests use the existing application and cluster without changing them. Each
test creates its own venue, seats and session and deletes them at the end.

## Before running
1. The cluster is up and the schema is loaded (see the main README, "How to run").
2. The virtual environment from `app/requirements.txt` is active. No extra packages.
3. Port 8765 is free. The tests start the application themselves.

## Run (from the repository root)
```powershell
python tests/run_all.py                    # everything, about 5 minutes
python tests/test_concurrency.py           # simultaneous transactions and insertions
python tests/test_retry_idempotency.py     # retries, idempotency, expired holds
python tests/failure_test.py               # kills roach1, roach2, roach3 one at a time
python tests/failure_test.py --nodes roach2 --down 60
```
Results are written to `tests/results/` as Markdown tables and JSON.

| File | Purpose |
|---|---|
| `common.py` | Test data, HTTP client, starting the app, saving results |
| `app_runner.py` | Starts the unchanged app and counts transaction retries |
| `test_concurrency.py` | Same seat, different seats, overlapping seats, parallel duplicates |
| `test_retry_idempotency.py` | 40001 retry, dropped connection, replay, rollback, expiry |
| `failure_test.py` | Node failure under traffic (the failure simulation script) |

`FAIL` means a required behaviour is broken. `FINDING` means a weakness to discuss.
A `FAIL` is currently expected for the expired hold test (see `docs/testing.md`).
