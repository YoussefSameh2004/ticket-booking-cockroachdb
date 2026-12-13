# Cluster Deployment

## Architecture

```
Application ──> HAProxy :26257 ──┬──> roach1
                                 ├──> roach2   (CockroachDB v23.1.30)
                                 └──> roach3
```

| Service | Role | Port on the host |
|---|---|---|
| roach1, roach2, roach3 | Database nodes, one data volume each | dashboards: 8090, 8081, 8082 |
| init | Initializes the cluster once, then exits | none |
| haproxy | Single entry point, load balancing and failover | 26257 (SQL), 8404 (status page) |

## How to run

Requirements: Docker with Docker Compose.

```bash
docker compose up -d
docker compose logs init      # expected: "Cluster is ready"
docker compose exec roach1 ./cockroach node status --insecure
```

Connection string for the application:

```
postgresql://root@localhost:26257/<database>?sslmode=disable
```

Stop with `docker compose down`. Adding `-v` also deletes the data.

## Networking

All containers share one Docker network and find each other by service name. Each node starts with `--join=roach1,roach2,roach3` and advertises its own name with `--advertise-addr`.

## Routing and failover

- HAProxy distributes new connections across the nodes in round-robin order.
- Every 2 seconds it checks each node at `/health?ready=1`.
- After 3 failed checks it stops sending traffic to that node and closes its open connections. The application must then reconnect and retry.
- After 2 successful checks the node receives traffic again.

## How Raft replication works here

- CockroachDB splits data into **ranges**. By default each range has **3 replicas**, so with 3 nodes every node holds a copy.
- The replicas of a range form a **Raft group** with one leader. A write goes to the leader and is committed once a majority (2 of 3) has stored it.
- One replica holds the **lease**. It serves reads and coordinates writes, and is normally also the Raft leader. Any node can accept a query and forwards it to the right replica.
- If a node fails, the remaining 2 replicas are still a majority. They elect a new leader and take over the lease, so the cluster keeps working after a short pause.
- With 2 nodes down there is no majority, so the affected ranges cannot serve requests until a node returns.
- A restarted node receives the changes it missed.

## Test results (13 December 2026)

| Test | Result |
|---|---|
| Node status after startup | 3 nodes available and live |
| 4 new connections through HAProxy | Served by nodes 2, 3, 1, 2 |
| Write and read with roach2 stopped | Succeeded, both rows returned |
| Restart roach2 | Container started again |

## Limitations

- `--insecure` disables TLS and authentication. It is suitable for this course project only.
- All nodes run on one machine, so a failure of that machine stops the cluster.
- There is a single HAProxy instance, which is itself a single point of failure.
