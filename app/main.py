from uuid import UUID
from typing import List

import psycopg
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from db import run_tx

app = FastAPI(title="Ticket Booking API")
HOLD_MINUTES = 10


class SeatsUnavailable(Exception): pass
class BookingNotPayable(Exception): pass
class NotFound(Exception): pass


class BookingIn(BaseModel):
    user_id: UUID
    session_id: UUID
    seat_ids: List[UUID] = Field(min_length=1, max_length=10)


def call(fn):
    """Run a transaction with retries and translate errors to HTTP codes."""
    try:
        return run_tx(fn)
    except SeatsUnavailable:
        raise HTTPException(409, "One or more seats are not available")
    except BookingNotPayable as e:
        raise HTTPException(409, str(e))
    except NotFound:
        raise HTTPException(404, "Not found")
    except (psycopg.errors.ForeignKeyViolation, psycopg.errors.CheckViolation):
        raise HTTPException(400, "Invalid user, session or data")
    except RuntimeError:
        raise HTTPException(503, "Database unavailable, try again")


def fetch_booking(c, booking_id):
    b = c.execute(
        "SELECT booking_id, user_id, session_id, status, total_amount, currency "
        "FROM bookings WHERE booking_id = %s", (booking_id,)).fetchone()
    if not b:
        return None
    seats = c.execute(
        "SELECT seat_id, unit_price FROM booking_seats "
        "WHERE booking_id = %s ORDER BY seat_id", (booking_id,)).fetchall()
    return {
        "booking_id": str(b[0]), "user_id": str(b[1]), "session_id": str(b[2]),
        "status": b[3], "total_amount": str(b[4]), "currency": b[5],
        "seats": [{"seat_id": str(s[0]), "unit_price": str(s[1])} for s in seats],
    }


@app.get("/health")
def health():
    return {"db_time": str(run_tx(lambda c: c.execute("SELECT now()").fetchone()[0]))}


@app.get("/sessions/{session_id}/seats")
def seats(session_id: UUID):
    def q(c):
        rows = c.execute(
            "SELECT seat_id, status, ticket_price FROM event_seat_inventory "
            "WHERE session_id = %s ORDER BY seat_id LIMIT 100", (session_id,)
        ).fetchall()
        return [{"seat_id": str(r[0]), "status": r[1], "price": str(r[2])} for r in rows]
    return call(q)


@app.post("/bookings")
def create_booking(body: BookingIn, idempotency_key: UUID = Header(...)):
    seat_ids = list(set(body.seat_ids))

    def tx(c):
        # 1. Idempotency: insert the booking; if the key already exists, return the old one.
        row = c.execute(
            "INSERT INTO bookings (user_id, session_id, idempotency_key, total_amount) "
            "VALUES (%s, %s, %s, 0) "
            "ON CONFLICT (user_id, idempotency_key) DO NOTHING RETURNING booking_id",
            (body.user_id, body.session_id, idempotency_key)).fetchone()
        if row is None:
            old = c.execute(
                "SELECT booking_id FROM bookings WHERE user_id = %s AND idempotency_key = %s",
                (body.user_id, idempotency_key)).fetchone()
            result = fetch_booking(c, old[0])
            result["replayed"] = True
            return result
        booking_id = row[0]

        # 2. Hold every requested seat that is free (or whose hold expired).
        held = c.execute(
            f"UPDATE event_seat_inventory SET status = 'HELD', booking_id = %s, "
            f"hold_expires_at = now() + INTERVAL '{HOLD_MINUTES} minutes' "
            f"WHERE session_id = %s AND seat_id = ANY(%s) "
            f"AND (status = 'AVAILABLE' OR (status = 'HELD' AND hold_expires_at < now())) "
            f"RETURNING seat_id, ticket_price",
            (booking_id, body.session_id, seat_ids)).fetchall()

        # 3. All-or-nothing: raising here rolls back the whole transaction.
        if len(held) != len(seat_ids):
            raise SeatsUnavailable()

        # 4. Record seats with the price at purchase time, then the total.
        for seat_id, price in held:
            c.execute(
                "INSERT INTO booking_seats (booking_id, session_id, seat_id, unit_price) "
                "VALUES (%s, %s, %s, %s)", (booking_id, body.session_id, seat_id, price))
        c.execute("UPDATE bookings SET total_amount = %s WHERE booking_id = %s",
                  (sum(p for _, p in held), booking_id))

        result = fetch_booking(c, booking_id)
        result["replayed"] = False
        return result

    return call(tx)


@app.get("/bookings/{booking_id}")
def get_booking(booking_id: UUID):
    result = call(lambda c: fetch_booking(c, booking_id))
    if result is None:
        raise HTTPException(404, "Booking not found")
    return result


@app.post("/bookings/{booking_id}/pay")
def pay(booking_id: UUID, idempotency_key: UUID = Header(...)):
    def tx(c):
        old = c.execute(
            "SELECT payment_id, status, amount FROM payments WHERE idempotency_key = %s",
            (idempotency_key,)).fetchone()
        if old:
            return {"payment_id": str(old[0]), "status": old[1],
                    "amount": str(old[2]), "replayed": True}

        b = c.execute(
            "SELECT status, total_amount FROM bookings WHERE booking_id = %s FOR UPDATE",
            (booking_id,)).fetchone()
        if not b:
            raise NotFound()
        if b[0] != "PENDING":
            raise BookingNotPayable(f"Booking is {b[0]}")

        n_seats = c.execute("SELECT count(*) FROM booking_seats WHERE booking_id = %s",
                            (booking_id,)).fetchone()[0]
        n_held = c.execute(
            "SELECT count(*) FROM event_seat_inventory "
            "WHERE booking_id = %s AND status = 'HELD' AND hold_expires_at > now()",
            (booking_id,)).fetchone()[0]
        if n_held != n_seats:
            raise BookingNotPayable("Seat hold expired")

        pid = c.execute(
            "INSERT INTO payments (booking_id, idempotency_key, amount, status) "
            "VALUES (%s, %s, %s, 'SUCCESS') RETURNING payment_id",
            (booking_id, idempotency_key, b[1])).fetchone()[0]
        c.execute("UPDATE bookings SET status = 'CONFIRMED' WHERE booking_id = %s", (booking_id,))
        c.execute("UPDATE event_seat_inventory SET status = 'BOOKED', hold_expires_at = NULL "
                  "WHERE booking_id = %s", (booking_id,))
        return {"payment_id": str(pid), "status": "SUCCESS",
                "amount": str(b[1]), "replayed": False}

    return call(tx)


@app.post("/admin/expire-holds")
def expire_holds():
    def tx(c):
        rows = c.execute(
            "UPDATE event_seat_inventory SET status = 'AVAILABLE', booking_id = NULL, "
            "hold_expires_at = NULL WHERE status = 'HELD' AND hold_expires_at < now() "
            "RETURNING booking_id").fetchall()
        booking_ids = list({r[0] for r in rows})
        if booking_ids:
            c.execute("UPDATE bookings SET status = 'EXPIRED' "
                      "WHERE booking_id = ANY(%s) AND status = 'PENDING'", (booking_ids,))
        return {"seats_released": len(rows), "bookings_expired": len(booking_ids)}
    return call(tx)