# Retry and idempotency test results

Run at: 2026-12-14 17:49

| Test | Observed | Result |
|---|---|---|
| Real 40001 conflict is retried | final value 2, attempts 3, errors 0 | PASS |
| run_tx retries SerializationFailure | result 1 after 4 attempts | PASS |
| run_tx retries a dropped connection | result 1 after 3 attempts | PASS |
| run_tx stops after 6 attempts | gave up after 6 attempts | PASS |
| Repeated booking and payment are replayed | booking 200/200, payment 200/200, second ones replayed | PASS |
| Failed booking is fully rolled back | first 409, free seat stayed AVAILABLE, retry 200 | PASS |
| Expired hold cannot be paid and is released | pay 409, booking PENDING, seat rebooked 200 | FAIL |
| Booking key reused with other data is rejected | same key with different seats returned 200 | FINDING |
| Payment key reused on another booking is rejected | reusing booking 1's key on booking 2 returned 200; booking 2 is PENDING | FINDING |
| Booking that lost its hold becomes EXPIRED | old booking is PENDING after losing its seat | FINDING |
