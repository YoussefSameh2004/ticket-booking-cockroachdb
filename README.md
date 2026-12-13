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
