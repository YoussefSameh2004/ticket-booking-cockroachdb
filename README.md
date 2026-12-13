# Distributed Ticket Booking System (CockroachDB v23.1)

## How to run
~~~
docker compose up -d
docker compose cp schema/schema.sql roach1:/tmp/schema.sql
docker compose exec roach1 ./cockroach sql --insecure --host=haproxy:26257 -e "CREATE DATABASE ticketing"
docker compose exec roach1 ./cockroach sql --insecure --host=haproxy:26257 -d ticketing -f /tmp/schema.sql
~~~

Load the schema only once.

- App connection: postgresql://root@localhost:26257/ticketing?sslmode=disable
- Database dashboard: http://localhost:8090
- HAProxy status: http://localhost:8404

See the docs folder for the deployment and database design.

## Application (FastAPI + Psycopg 3)

REST API for the ticket booking system. Every database operation runs through
`run_tx()` in `app/db.py`, which:
- retries the whole transaction on serialization failures (SQLSTATE `40001`),
- discards dead connections and retries when a node goes down,
- uses exponential backoff with jitter (max 6 attempts).

### Prerequisites
- Docker Desktop, Python 3.11+, Git
- The cluster running and the schema loaded (see "How to run" above)

### 1. Load the seed data (once)
```powershell
docker compose cp schema/seed.sql roach1:/tmp/seed.sql
docker compose exec roach1 ./cockroach sql --insecure --host=haproxy:26257 -d ticketing -f /tmp/seed.sql
```
Creates 4 users, 1 venue with 50 seats, 1 event, 1 session and 50 available seats.

### 2. Run the app
```powershell
cd app
python -m venv venv
venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn main:app --reload
```
- API: http://localhost:8000
- Interactive docs (try every endpoint): http://localhost:8000/docs
- Database URL defaults to `postgresql://root@localhost:26257/ticketing?sslmode=disable`
  (through HAProxy). Override it with the `DB_URL` environment variable.

### Test data IDs
| What | ID |
|---|---|
| Customer A | `00000000-0000-0000-0000-000000000011` |
| Customer B | `00000000-0000-0000-0000-000000000012` |
| Customer C | `00000000-0000-0000-0000-000000000013` |
| Session (50 seats) | `00000000-0000-0000-0000-0000000000b1` |

### Endpoints
| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Checks the DB connection, returns the DB time |
| GET | `/sessions/{session_id}/seats` | Lists seats and their status |
| POST | `/bookings` | Holds seats for a user (needs `Idempotency-Key` header) |
| GET | `/bookings/{booking_id}` | Booking details |
| POST | `/bookings/{booking_id}/pay` | Pays and confirms (needs `Idempotency-Key` header) |
| POST | `/admin/expire-holds` | Releases seats whose 10-minute hold expired |

`POST /bookings` body:
```json
{
  "user_id": "00000000-0000-0000-0000-000000000011",
  "session_id": "00000000-0000-0000-0000-0000000000b1",
  "seat_ids": ["<seat_id_1>", "<seat_id_2>"]
}
```
Maximum 10 seats per booking. Get seat IDs from `GET /sessions/{id}/seats`.

### Idempotency
- Send a header `Idempotency-Key: <UUID>` on `POST /bookings` and `POST /bookings/{id}/pay`.
- Use a **new UUID for each new request**. Repeat the **same** UUID only to retry the same request.
- A repeated request returns the original result with `"replayed": true` and changes nothing.
- Generate a UUID in PowerShell with `[guid]::NewGuid()`, or use `uuid.uuid4()` in Python.

### Response codes
| Code | Meaning |
|---|---|
| 200 | Success (check `replayed`) |
| 400 | Invalid user, session or data |
| 404 | Booking not found |
| 409 | Seat already taken or held / booking not payable (already paid, hold expired) |
| 422 | Bad request format (for example, an invalid UUID) |
| 503 | Database unavailable after all retries (client may retry with the same key) |

409 on `/bookings` is the expected outcome when several clients fight for the same seat.

### Quick manual test
1. `GET /sessions/<session_id>/seats` and copy two seat IDs.
2. `POST /bookings` with a new key. Expect `PENDING` and `replayed: false`.
3. Send the identical request again. Expect the same `booking_id` and `replayed: true`.
4. `POST /bookings` with a new key and the same seats for another user. Expect 409.
5. `POST /bookings/{id}/pay` with a new key. Expect `SUCCESS`, then `GET /bookings/{id}` shows `CONFIRMED`.

### Node failure demo
With the app running and requests flowing:
```powershell
docker compose stop roach2      # kill a node
docker compose start roach2     # bring it back
```
Requests keep working through HAProxy. Requests in flight at the moment of the kill
may be retried, which is safe because of the idempotency keys.
Cluster state: http://localhost:8090 (DB Console), http://localhost:8404 (HAProxy).

### Reset the test data (between test or load runs)
There are only 50 seats, so they run out quickly. Run this to free them all:
```powershell
docker compose exec roach1 ./cockroach sql --insecure --host=haproxy:26257 -d ticketing -e "DELETE FROM payments WHERE true; DELETE FROM booking_seats WHERE true; UPDATE event_seat_inventory SET status='AVAILABLE', booking_id=NULL, hold_expires_at=NULL WHERE true; DELETE FROM bookings WHERE true;"
```

### Notes for testing and load-testing members
- **Concurrent booking test:** many clients booking the same seats should produce exactly one
  200 and the rest 409, never a double booking. Verify with
  `SELECT seat_id, count(*) FROM booking_seats GROUP BY seat_id HAVING count(*) > 1;`
  (it should return 0 rows).
- **Idempotency test:** send the same request with the same key several times in parallel and
  confirm that only one booking exists.
- **Failover test:** stop a node during a run, then compare success and failure counts.
- The app does not yet log retry counts.