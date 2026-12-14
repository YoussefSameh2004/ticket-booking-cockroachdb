# Database Design — Distributed Ticket Booking System

## 1. Overview

The system is designed to manage event ticket reservations using CockroachDB v23.1 as its distributed relational database.

It supports customers, event organizers, venues, scheduled event sessions, assigned seating, reservations, and simulated payments.

The database is designed to maintain consistency under concurrent booking requests and tolerate individual database node failures.

## 2. Database Design Approach

The database uses a normalized relational model consisting of nine core tables:

1. users
2. venues
3. venue_seats
4. events
5. event_sessions
6. bookings
7. event_seat_inventory
8. booking_seats
9. payments

Physical seats are separated from session-specific inventory to support multiple event sessions at the same venue.

Booking seat records preserve historical ticket prices independently of current inventory prices.

## 3. Primary Key Strategy

UUIDs are used for primary keys to avoid dependence on sequential identifiers.

The event_seat_inventory table uses a composite primary key consisting of session_id and seat_id.

This guarantees that each physical seat has exactly one inventory record per event session.

## 4. Referential Integrity

Foreign keys maintain relationships between users, events, venues, sessions, bookings, seats, and payments.

Composite foreign keys enforce additional consistency rules, including ensuring that a session only uses seats belonging to its assigned venue.

Check constraints restrict invalid role, status, and monetary values.

## 5. Concurrency and Double-Booking Prevention

CockroachDB's serializable transaction isolation is used to protect concurrent booking operations.

Seat reservation uses conditional updates that only succeed when the requested seat is available or its previous hold has expired.

All requested seats must be reserved successfully within one transaction. Otherwise, the transaction is rolled back.

This prevents multiple customers from successfully booking the same seat.

## 6. Idempotency

Bookings and payments use unique idempotency keys.

Booking requests enforce uniqueness using the combination of user_id and idempotency_key.

Payment requests use a unique idempotency key.

This prevents duplicate logical operations when requests are retried after network failures.


## 7. Distributed Database Strategy

The database runs as a three-node CockroachDB cluster.

CockroachDB automatically distributes data across nodes using ranges. Ranges are replicated using the Raft consensus protocol, with the intended replication factor configured to provide three replicas per range.

The cluster relies on CockroachDB's automatic range splitting, placement, and rebalancing mechanisms. Tables and records are not manually assigned to individual nodes.

UUID-based primary keys avoid monotonically increasing identifier patterns that can create sequential-insert hotspots.

The event_seat_inventory table uses a composite primary key consisting of (session_id, seat_id). This supports efficient session-based seat lookups and enforces uniqueness for each seat within a session.

However, this key structure may concentrate write activity for highly popular sessions. The [performance results](../benchmarks/results/performance.md) compare parallel requests for different seats with a race for one seat.

Related records are not guaranteed to reside on the same node. Distributed transactions may therefore be required when operations involve multiple ranges.


## 8. Indexing Strategy

Indexes are created to support common access patterns:

- Events by organizer.
- Sessions by event and start time.
- Bookings by customer and creation time.
- Bookings by session and status.
- Seat inventory by session and availability status.
- Expired seat holds.
- Booking seats by session.
- Payments by booking.

Indexes are selected to improve query performance while limiting unnecessary write overhead.

## 9. Transaction Management

The application implements three principal transactional workflows:

- Booking creation and seat reservation.
- Payment processing and booking confirmation.
- Booking expiration and seat release.

All related database changes are performed atomically.

Serialization failures are handled by retrying transactions, while idempotency keys protect against duplicate requests. Replays with changed inputs return HTTP 409. An expired booking is marked EXPIRED when its hold is released or taken over, and any remaining seats are released in the same transaction.

## 10. Availability

The intended replication factor is three replicas per range, distributed across the cluster.

With three replicas, a majority of two replicas is required to commit writes. Consequently, the cluster can tolerate one node failure while maintaining quorum, provided the remaining replicas are healthy and available.

Node failure testing verifies that the application can continue performing supported operations through the surviving nodes and recover when the failed node rejoins.

The application uses retry and reconnection mechanisms to handle transient connection failures.


## 11. Performance Evaluation

Concurrent booking requests and simultaneous insertions are tested under load.

Performance evaluation includes:

- Transaction throughput.
- Average and percentile latency.
- Successful and failed transaction counts.
- Serialization retry counts.
- Node workload and range distribution.
- Recovery behavior after node failure.
- Range distribution and replica placement across nodes.
- Write concentration and contention for popular event sessions.
