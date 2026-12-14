# Distributed Ticket Booking System

A FastAPI REST service for reserving and paying for event seats, backed by three CockroachDB v23.1.30 nodes. HAProxy routes new Psycopg connections across healthy nodes. CockroachDB replicates ranges across the cluster, and the API retries transient transactions.

[Final PDF report](output/pdf/final-report.pdf) · [Performance results](benchmarks/results/performance.md) · [Failure results](benchmarks/results/node_failure.md) · [Schema](schema/schema.sql) · [ERD](docs/erd.png)

## Start the cluster and API

Use Docker with the Compose plugin. Run these commands from the repository root.

```sh
docker compose up -d
docker compose wait init
docker compose exec -T roach1 ./cockroach node status --insecure
```

On a new volume, create the database, apply the schema, and load the sample data once. The setup commands connect to the initialized node directly so they can run while HAProxy completes its first readiness checks.

```sh
docker compose cp schema/schema.sql roach1:/tmp/schema.sql
docker compose cp schema/seed.sql roach1:/tmp/seed.sql
docker compose exec -T roach1 ./cockroach sql --insecure -e "CREATE DATABASE IF NOT EXISTS ticketing"
docker compose exec -T roach1 ./cockroach sql --insecure -d ticketing -f /tmp/schema.sql
docker compose exec -T roach1 ./cockroach sql --insecure -d ticketing -f /tmp/seed.sql
```

```sh
docker compose up -d --build --wait --wait-timeout 90 api
curl -fsS http://127.0.0.1:8000/health
```

| Service | Local endpoint |
|---|---|
| Interactive API | [127.0.0.1:8000/docs](http://127.0.0.1:8000/docs) |
| SQL through HAProxy | `postgresql://root@127.0.0.1:26257/ticketing?sslmode=disable` |
| HAProxy backends | [127.0.0.1:8404](http://127.0.0.1:8404/) |
| CockroachDB consoles | [roach1](http://127.0.0.1:8090/), [roach2](http://127.0.0.1:8081/), [roach3](http://127.0.0.1:8082/) |

The API container uses `haproxy:26257` over the Compose network. For host development, install the Python dependencies below, then run `python -m uvicorn main:app --app-dir app` with port 8000 free. Set `DB_URL` to override the host SQL URL.

Stop the services with `docker compose --profile api down`. For this local course deployment, the database uses insecure mode and all published ports are bound to loopback.

## Book a seat

1. List the 50 seeded seats with `GET /sessions/00000000-0000-0000-0000-0000000000b1/seats`.
2. Send `POST /bookings` with an `Idempotency-Key: <UUID>` header and the following body. A successful booking holds the seats for ten minutes.

   ```json
   {
     "user_id": "00000000-0000-0000-0000-000000000011",
     "session_id": "00000000-0000-0000-0000-0000000000b1",
     "seat_ids": ["<seat_id from step 1>"]
   }
   ```

3. Call `POST /bookings/{booking_id}/pay` with a new key to simulate payment, then `GET /bookings/{booking_id}` to verify the `CONFIRMED` status.

A client retry should reuse the same key and request data. A replay returns the original booking or payment ID with `replayed: true`. If two customers race for a seat, the loser receives HTTP 409. The API also returns 409 when a key is reused for different request data. `POST /admin/expire-holds` releases expired seats and marks the affected bookings `EXPIRED`. Other responses include 400 for invalid reference data, 404 for a missing booking, 422 for invalid request format, and 503 after database retries are exhausted.

## Reproduce the measurements

Create a Python 3.12 environment on the host.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r app/requirements.txt
```

In PowerShell, use `py -3.12 -m venv .venv` and `.venv\Scripts\Activate.ps1`.

Run the healthy-load benchmark while the Compose API is up. It runs 400 seat-list requests and 400 distinct-seat bookings per client level (1, 5, 10, 20), plus a 32-client same-seat race. It repeats each batch three times, verifies writes in SQL, and records SQL counters and voting replica placement for every node.

```sh
python benchmarks/run.py
```

Run the reliability suite separately on the local lab cluster. It starts a second API process on port 8765 and kills each database node in turn while creating bookings.

```sh
TEST_RESULTS_DIR=benchmarks/runs/reliability python tests/run_all.py
```

In PowerShell, set `$env:TEST_RESULTS_DIR = 'benchmarks/runs/reliability'` before running the command. Both suites create and remove their own test fixtures. Run them sequentially on a quiet cluster so the load measurements represent the benchmark workload.

## Integration handoff

| Area | Review together |
|---|---|
| Cluster and schema | Start from fresh volumes, confirm the three nodes are healthy, and compare [cluster deployment](docs/deployment.md) with the [schema and ERD](docs/database-design.md). |
| API | Confirm the request contract in the interactive docs, then review key reuse, hold expiry, and the payment race. |
| Reliability and benchmark | Follow the [test guide](tests/README.md), compare correctness outcomes and node counters, and keep the measured JSON with each rerun. |
| Submission | Submit the GitHub repository and the [final PDF report](output/pdf/final-report.pdf) alongside the team's schema and ERD. |
