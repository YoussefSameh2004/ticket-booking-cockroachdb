
-- ============================================================
-- Distributed Ticket Booking System
-- Course: Distributed Database Systems - Fall 2026
-- Database: CockroachDB v23.1
--
-- Schema: 9 tables
-- ============================================================


-- ============================================================
-- 1. USERS
-- Customers and organizers share the same table.
-- ============================================================

CREATE TABLE users (
    user_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    full_name STRING NOT NULL,
    email STRING NOT NULL UNIQUE,
    password_hash STRING NOT NULL,

    role STRING NOT NULL
        CHECK (role IN ('CUSTOMER', 'ORGANIZER')),

    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);


-- ============================================================
-- 2. VENUES
-- Physical event locations.
-- ============================================================

CREATE TABLE venues (
    venue_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    name STRING NOT NULL,
    address STRING NOT NULL,
    city STRING NOT NULL,

    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);


-- ============================================================
-- 3. VENUE SEATS
-- Physical seats belonging to a venue.
-- Independent of event sessions.
-- ============================================================

CREATE TABLE venue_seats (
    seat_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    venue_id UUID NOT NULL
        REFERENCES venues(venue_id) ON DELETE RESTRICT,

    section STRING NOT NULL,
    row_label STRING NOT NULL,
    seat_number INT NOT NULL,
    seat_label STRING NOT NULL,

    CONSTRAINT uq_venue_seat_label
        UNIQUE (venue_id, seat_label),

    CONSTRAINT uq_seat_venue
        UNIQUE (seat_id, venue_id),

    CONSTRAINT chk_seat_number
        CHECK (seat_number > 0)
);


-- ============================================================
-- 4. EVENTS
-- Events created by organizers.
-- ============================================================

CREATE TABLE events (
    event_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    organizer_id UUID NOT NULL
        REFERENCES users(user_id) ON DELETE RESTRICT,

    title STRING NOT NULL,
    description STRING,
    category STRING NOT NULL,

    status STRING NOT NULL DEFAULT 'DRAFT'
        CHECK (
            status IN (
                'DRAFT',
                'PUBLISHED',
                'CANCELLED'
            )
        ),

    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);


-- ============================================================
-- 5. EVENT SESSIONS
-- A single event can have multiple scheduled sessions.
-- Each session takes place at one venue.
-- ============================================================

CREATE TABLE event_sessions (
    session_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    event_id UUID NOT NULL
        REFERENCES events(event_id) ON DELETE RESTRICT,

    venue_id UUID NOT NULL
        REFERENCES venues(venue_id) ON DELETE RESTRICT,

    starts_at TIMESTAMPTZ NOT NULL,
    ends_at TIMESTAMPTZ NOT NULL,

    status STRING NOT NULL DEFAULT 'SCHEDULED'
        CHECK (
            status IN (
                'SCHEDULED',
                'CANCELLED',
                'COMPLETED'
            )
        ),

    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT chk_session_dates
        CHECK (ends_at > starts_at),

    CONSTRAINT uq_session_venue
        UNIQUE (session_id, venue_id)
);


-- ============================================================
-- 6. BOOKINGS
-- A booking belongs to one customer and one event session.
-- Idempotency prevents duplicate booking requests.
-- ============================================================

CREATE TABLE bookings (
    booking_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    user_id UUID NOT NULL
        REFERENCES users(user_id) ON DELETE RESTRICT,

    session_id UUID NOT NULL
        REFERENCES event_sessions(session_id) ON DELETE RESTRICT,

    idempotency_key UUID NOT NULL,

    status STRING NOT NULL DEFAULT 'PENDING'
        CHECK (
            status IN (
                'PENDING',
                'CONFIRMED',
                'EXPIRED',
                'CANCELLED'
            )
        ),

    total_amount DECIMAL(12,2) NOT NULL
        CHECK (total_amount >= 0),

    currency STRING NOT NULL DEFAULT 'EGP',

    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT uq_booking_idempotency
        UNIQUE (user_id, idempotency_key),

    CONSTRAINT uq_booking_session
        UNIQUE (booking_id, session_id)
);


-- ============================================================
-- 7. EVENT SEAT INVENTORY
-- Tracks availability of each physical seat per session.
--
-- Composite PK guarantees one inventory record per
-- physical seat per event session.
--
-- ticket_price stores the current session-specific price.
-- booking_seats stores the historical purchase price.
-- ============================================================

CREATE TABLE event_seat_inventory (
    session_id UUID NOT NULL,
    seat_id UUID NOT NULL,
    venue_id UUID NOT NULL,

    status STRING NOT NULL DEFAULT 'AVAILABLE'
        CHECK (
            status IN (
                'AVAILABLE',
                'HELD',
                'BOOKED'
            )
        ),

    booking_id UUID,
    hold_expires_at TIMESTAMPTZ,

    ticket_price DECIMAL(12,2) NOT NULL
        CHECK (ticket_price >= 0),

    PRIMARY KEY (session_id, seat_id),

    -- Session must belong to the specified venue.
    CONSTRAINT fk_inventory_session_venue
        FOREIGN KEY (session_id, venue_id)
        REFERENCES event_sessions(session_id, venue_id)
        ON DELETE RESTRICT,

    -- Physical seat must belong to the same venue.
    CONSTRAINT fk_inventory_seat_venue
        FOREIGN KEY (seat_id, venue_id)
        REFERENCES venue_seats(seat_id, venue_id)
        ON DELETE RESTRICT,

    -- Booking must belong to the same event session.
    CONSTRAINT fk_inventory_booking
        FOREIGN KEY (booking_id, session_id)
        REFERENCES bookings(booking_id, session_id)
        ON DELETE RESTRICT,

    -- Inventory state consistency.
    CONSTRAINT chk_inventory_state
        CHECK (
            (
                status = 'AVAILABLE'
                AND booking_id IS NULL
                AND hold_expires_at IS NULL
            )
            OR
            (
                status = 'HELD'
                AND booking_id IS NOT NULL
                AND hold_expires_at IS NOT NULL
            )
            OR
            (
                status = 'BOOKED'
                AND booking_id IS NOT NULL
                AND hold_expires_at IS NULL
            )
        )
);


-- ============================================================
-- 8. BOOKING SEATS
-- Records individual seats purchased in a booking.
-- Preserves historical ticket prices.
-- ============================================================

CREATE TABLE booking_seats (
    booking_id UUID NOT NULL,
    session_id UUID NOT NULL,
    seat_id UUID NOT NULL,

    unit_price DECIMAL(12,2) NOT NULL
        CHECK (unit_price >= 0),

    PRIMARY KEY (booking_id, seat_id),

    -- Booking and session must match.
    CONSTRAINT fk_booking_seats_booking
        FOREIGN KEY (booking_id, session_id)
        REFERENCES bookings(booking_id, session_id)
        ON DELETE RESTRICT,

    -- Seat must exist in the specified session inventory.
    CONSTRAINT fk_booking_seats_inventory
        FOREIGN KEY (session_id, seat_id)
        REFERENCES event_seat_inventory(session_id, seat_id)
        ON DELETE RESTRICT
);


-- ============================================================
-- 9. PAYMENTS
-- Stores simulated payment attempts.
-- Multiple attempts are allowed per booking.
-- ============================================================

CREATE TABLE payments (
    payment_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    booking_id UUID NOT NULL
        REFERENCES bookings(booking_id) ON DELETE RESTRICT,

    idempotency_key UUID NOT NULL UNIQUE,

    amount DECIMAL(12,2) NOT NULL
        CHECK (amount >= 0),

    currency STRING NOT NULL DEFAULT 'EGP',

    status STRING NOT NULL DEFAULT 'PENDING'
        CHECK (
            status IN (
                'PENDING',
                'SUCCESS',
                'FAILED',
                'REFUNDED'
            )
        ),

    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);


-- ============================================================
-- INDEXES
-- ============================================================


-- Events created by an organizer.
CREATE INDEX idx_events_organizer
ON events (organizer_id, created_at DESC);


-- Sessions belonging to an event, ordered by start time.
CREATE INDEX idx_sessions_event
ON event_sessions (event_id, starts_at);


-- Bookings belonging to a customer.
CREATE INDEX idx_bookings_user
ON bookings (user_id, created_at DESC);


-- Bookings associated with an event session.
CREATE INDEX idx_bookings_session
ON bookings (session_id, status);


-- Inventory lookup by session and availability status.
CREATE INDEX idx_inventory_session_status
ON event_seat_inventory (session_id, status, seat_id);


-- Find expired or expiring seat reservations.
CREATE INDEX idx_inventory_expiration
ON event_seat_inventory (status, hold_expires_at);


-- Find sessions in which a physical seat is allocated.
CREATE INDEX idx_inventory_seat
ON event_seat_inventory (seat_id, session_id);


-- Booking seats associated with a particular session.
CREATE INDEX idx_booking_seats_session
ON booking_seats (session_id, seat_id);


-- Payments associated with a booking.
CREATE INDEX idx_payments_booking
ON payments (booking_id, created_at DESC);


-- ============================================================
-- END OF SCHEMA
-- ============================================================
