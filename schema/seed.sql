-- Users: 1 organizer + 3 customers (fixed IDs so testing is easy)
INSERT INTO users (user_id, full_name, email, password_hash, role) VALUES
 ('00000000-0000-0000-0000-000000000001','Org One','org@test.com','x','ORGANIZER'),
 ('00000000-0000-0000-0000-000000000011','Customer A','a@test.com','x','CUSTOMER'),
 ('00000000-0000-0000-0000-000000000012','Customer B','b@test.com','x','CUSTOMER'),
 ('00000000-0000-0000-0000-000000000013','Customer C','c@test.com','x','CUSTOMER');

-- One venue with 50 seats (rows A-E, 10 seats each)
INSERT INTO venues (venue_id, name, address, city) VALUES
 ('00000000-0000-0000-0000-0000000000a1','Main Hall','1 Corniche St','Alexandria');

INSERT INTO venue_seats (venue_id, section, row_label, seat_number, seat_label)
SELECT '00000000-0000-0000-0000-0000000000a1', 'MAIN',
       chr(65 + ((n-1)//10)::INT),
       ((n-1) % 10 + 1)::INT,
       chr(65 + ((n-1)//10)::INT) || ((n-1) % 10 + 1)::STRING
FROM generate_series(1, 50) AS n;

-- One event with one session
INSERT INTO events (event_id, organizer_id, title, description, category, status) VALUES
 ('00000000-0000-0000-0000-0000000000e1','00000000-0000-0000-0000-000000000001',
  'Test Concert','Load test event','MUSIC','PUBLISHED');

INSERT INTO event_sessions (session_id, event_id, venue_id, starts_at, ends_at) VALUES
 ('00000000-0000-0000-0000-0000000000b1','00000000-0000-0000-0000-0000000000e1',
  '00000000-0000-0000-0000-0000000000a1', now() + INTERVAL '30 days', now() + INTERVAL '30 days 3 hours');

-- Inventory: every seat available for that session
INSERT INTO event_seat_inventory (session_id, seat_id, venue_id, ticket_price)
SELECT '00000000-0000-0000-0000-0000000000b1', seat_id, venue_id, 100.00
FROM venue_seats
WHERE venue_id = '00000000-0000-0000-0000-0000000000a1';