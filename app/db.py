import os, time, random
import psycopg
from psycopg_pool import ConnectionPool
from psycopg.errors import SerializationFailure

DB_URL = os.getenv(
    "DB_URL", "postgresql://root@localhost:26257/ticketing?sslmode=disable"
)

pool = ConnectionPool(DB_URL, min_size=2, max_size=10, open=True,
                      check=ConnectionPool.check_connection)

def run_tx(fn, max_retries=6):
    """Run fn(conn) as ONE transaction. Retry on 40001 and dropped connections."""
    for attempt in range(max_retries):
        try:
            with pool.connection() as conn:
                with conn.transaction():
                    return fn(conn)
        except SerializationFailure:
            pass
        except (psycopg.OperationalError, psycopg.InterfaceError):
            pass
        time.sleep(min(2 ** attempt * 0.05, 2) + random.random() * 0.05)
    raise RuntimeError("transaction failed after retries")