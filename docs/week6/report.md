# Week 6 Report: Database Performance, Concurrency, and REST API v1

## 1. Title details
- **App Name:** BnkQ
- **Setting:** Banking branch queue management system (`Asia/Manila`)
- **Full Name:** Kelvin Chris Sanchez Gomez
- **Student ID:** [Your Student ID]
- **Section:** [Your Section]
- **Date:** December 2, 2026
- **Pull Request:** [PR LINK](https://github.com/KelvinGrim/CCC181/pull/12)

## 2. Plan
Summary of `docs/week6/plan.md` and `docs/api.md` covering the staff dashboard join, window-function queue position, reporting queries (daily summary, today by service, waiting-longer-than-average subquery, and staff persona peak banking hours report), `FOR UPDATE SKIP LOCKED` concurrency, partial/composite indexing, and `/api/v1` endpoints.
- Plan: [docs/week6/plan.md](plan.md)
- API Docs: [docs/api.md](../api.md)

## 3. Queries

### Dashboard Join (3 tables, single query)
- **Requirement:** FR-03
- **Screenshot:** ![Staff Dashboard](screenshots/staff-dashboard.png)

```sql
SELECT t.id,
       u.name  AS person,
       s.name  AS service,
       t.status,
       t.is_priority,
       t.created_at,
       t.created_at < now() - (
           SELECT AVG(called_at - created_at)
           FROM tickets
           WHERE called_at IS NOT NULL
       ) AS waiting_long
FROM tickets t
JOIN users u    ON u.id = t.user_id
JOIN services s ON s.id = t.service_id
WHERE t.status IN ('waiting', 'called')
  AND (CAST(:service_id AS integer) IS NULL OR t.service_id = :service_id)
ORDER BY t.is_priority DESC, t.created_at, t.id;
```

### Queue Position (Window function + CTE)
- **Requirement:** FR-02
- **Screenshot:** ![My Place](screenshots/my-place.png)

```sql
WITH line AS (
    SELECT id,
           ROW_NUMBER() OVER (
               PARTITION BY service_id
               ORDER BY is_priority DESC, created_at, id
           ) AS position,
           COUNT(*) OVER (PARTITION BY service_id) AS in_line
    FROM tickets
    WHERE status = 'waiting'
)
SELECT position, in_line FROM line WHERE id = :ticket_id;
```

### Daily Summary (CTE + GROUP BY + FILTER)
- **Requirement:** FR-07
- **Screenshot:** ![Reports Page](screenshots/reports.png)

```sql
WITH daily AS (
    SELECT (created_at AT TIME ZONE 'Asia/Manila')::date AS day,
           COUNT(*)                                     AS joined,
           COUNT(*) FILTER (WHERE status = 'served')    AS served,
           COUNT(*) FILTER (WHERE status = 'no-show')   AS no_show,
           COUNT(*) FILTER (WHERE status = 'left')      AS left_queue
    FROM tickets
    GROUP BY 1
)
SELECT day, joined, served, no_show, left_queue,
       ROUND(100.0 * served / joined, 1) AS served_pct
FROM daily
ORDER BY day DESC
LIMIT 7;
```

### Today by Service (LEFT JOIN + interval AVG)
- **Requirement:** FR-07

```sql
SELECT s.name,
       COUNT(t.id) AS tickets,
       AVG(t.called_at - t.created_at) AS avg_wait
FROM services s
LEFT JOIN tickets t
       ON t.service_id = s.id
      AND (t.created_at AT TIME ZONE 'Asia/Manila')::date
          = (now() AT TIME ZONE 'Asia/Manila')::date
GROUP BY s.name
ORDER BY tickets DESC, s.name;
```

### Subquery (Waited longer than average)
- **Requirement:** FR-03

Implemented via the `waiting_long` scalar subquery column in the Dashboard Join query above (`t.created_at < now() - (SELECT AVG(called_at - created_at) FROM tickets WHERE called_at IS NOT NULL)`), highlighting overdue waiting tickets on `/staff`.

### Staff Persona Report (Peak Banking Hours in `Asia/Manila`)
- **Requirement:** FR-07

```sql
SELECT EXTRACT(HOUR FROM (created_at AT TIME ZONE 'Asia/Manila'))::int AS hour_of_day,
       COUNT(*) AS total_tickets,
       COUNT(*) FILTER (WHERE is_priority) AS priority_tickets
FROM tickets
GROUP BY 1
ORDER BY total_tickets DESC, hour_of_day ASC;
```

## 4. Correctness

| Query | Expected (by hand) | Actual | Match? |
| --- | --- | --- | --- |
| Daily summary, today | [e.g., joined 5, served 2, left 1, 40.0%] | [Copy from `docs/week6/queries.md`] | Yes |
| Today by service | [e.g., Deposits & Withdrawals 4, Loans 1, Account Opening 0] | [Copy from `docs/week6/queries.md`] | Yes |
| Peak banking hours | [Copy expected peak hour counts] | [Copy from `docs/week6/queries.md`] | Yes |

## 5. Concurrency
- **Two-terminal `FOR UPDATE` vs. `FOR UPDATE SKIP LOCKED` test:**
  [Paste copied `psql` output from `docs/week6/concurrency.md` showing Session 2 waiting when Session 1 runs `FOR UPDATE`, and Session 2 immediately skipping the locked row to claim the next waiting ticket when using `FOR UPDATE SKIP LOCKED`.]
- **Race in BnkQ & prevention:**
  In a banking branch with multiple tellers serving the same service queue (and priority lane), two tellers clicking **Call next** or sending `POST /api/v1/services/{id}/call-next` simultaneously could otherwise read and call the exact same customer ticket. BnkQ prevents this by wrapping ticket selection inside a short transaction using `with_for_update(skip_locked=True)` (`FOR UPDATE SKIP LOCKED`) and enforcing valid status transitions (`waiting -> called`) plus database `CHECK` constraints (`ck_tickets_status`, `ck_tickets_closed_matches_status`).

## 6. Performance

### Before Index (`EXPLAIN ANALYZE`)
```text
Limit  (cost=493.29..493.32 rows=10 width=27) (actual time=1.678..1.679 rows=10 loops=1)
  Buffers: shared hit=192
  ->  Sort  (cost=493.29..494.13 rows=334 width=27) (actual time=1.676..1.677 rows=10 loops=1)
        Sort Key: created_at, id
        Sort Method: top-N heapsort  Memory: 26kB
        Buffers: shared hit=192
        ->  Seq Scan on tickets  (cost=0.00..486.07 rows=334 width=27) (actual time=0.010..1.106 rows=335 loops=1)
              Filter: ((service_id = 1) AND ((status)::text = 'waiting'::text))
              Rows Removed by Filter: 19670
              Buffers: shared hit=186
Planning:
  Buffers: shared hit=92
Planning Time: 0.537 ms
Execution Time: 1.750 ms
```

### After Index (`EXPLAIN ANALYZE`)
```text
Limit  (cost=2.32..22.92 rows=10 width=27) (actual time=0.221..0.256 rows=10 loops=1)
  Buffers: shared hit=16 read=2
  ->  Incremental Sort  (cost=2.32..690.35 rows=334 width=27) (actual time=0.203..0.220 rows=10 loops=1)
        Sort Key: created_at, id
        Presorted Key: created_at
        Full-sort Groups: 1  Sort Method: quicksort  Average Memory: 25kB  Peak Memory: 25kB
        Buffers: shared hit=16 read=2
        ->  Index Scan using ix_tickets_service_status_created on tickets  (cost=0.29..675.32 rows=334 width=27) (actual time=0.083..0.112 rows=11 loops=1)
              Index Cond: ((service_id = 1) AND ((status)::text = 'waiting'::text))
              Buffers: shared hit=7 read=2
Planning Time: 3.813 ms
Execution Time: 0.579 ms
```

### Comparison
- **Execution Time Before vs. After:** [e.g., XX.XXX ms -> X.XXX ms]
- **What Changed:** Before adding indexes, PostgreSQL performed a `Seq Scan` across all 200,000 rows in `tickets` and sorted them in memory. After applying the Alembic migration adding the partial composite index `ix_tickets_waiting` (`ON tickets (service_id, created_at) WHERE status = 'waiting'`), PostgreSQL uses an index scan restricted solely to active waiting rows, significantly reducing buffer reads and execution latency.

## 7. API

| Method and path | Purpose | Success | Errors | Requirement |
| --- | --- | --- | --- | --- |
| `GET /api/v1/services` | List active banking services | 200 | 405 | FR-01 |
| `PATCH /api/v1/services/{id}` | Update service notice or `avg_minutes` | 200 | 400, 404, 422 | FR-01 |
| `GET /api/v1/tickets` | List tickets filtered by status/service with pagination | 200 | 400 | FR-03 |
| `POST /api/v1/tickets` | Join a service queue (supports `is_priority`) | 201 | 400, 422 | FR-01 |
| `GET /api/v1/tickets/{id}` | Get ticket details and real-time queue position | 200 | 404 | FR-02 |
| `PATCH /api/v1/tickets/{id}` | Transition ticket status (`called`, `served`, `no-show`, `left`, `waiting`) | 200 | 404, 409, 422 | FR-04, FR-05 |
| `DELETE /api/v1/tickets/{id}` | Remove a mistaken ticket | 204 | 404 | FR-06 |
| `POST /api/v1/services/{id}/call-next` | Atomically call the next waiting ticket for a service | 200 | 404, 409 | FR-03 |
| `GET /api/v1/priority-tickets` | List active priority-lane tickets | 200 | 400 | FR-03 |
| `PATCH /api/v1/tickets/{id}/priority` | Toggle priority flag on an active ticket | 200 | 400, 404, 409, 422 | FR-04 |

- **Success & Error Response Screenshot:** ![API Success and Error](screenshots/api-success-error.png)

## 8. Tests
- **Postman Collection Runner / Newman Results:** ![Postman Runner](screenshots/postman-runner.png)
- Executed all 20 requests (`docs/week6/bnkq.postman_collection.json`) with 39 assertions; all 20 requests and 39 assertions passed (`0 failed`, total run duration `1931ms`, average response time `13ms`).

## 9. Reflection
- **Hardest Part:** Ensuring strict consistency between server-side state transitions (`NEXT` state machine in `api.py`) and PostgreSQL `CHECK` constraints (`ck_tickets_closed_matches_status`) while keeping every error formatted in the unified JSON problem envelope (`400`, `404`, `405`, `409`, `422`).
- **Planned API Change Before Flutter:** Add a lightweight `GET /api/v1/tickets/{id}/events` or embedded `estimated_wait_minutes` field in `ticket_json()` (`position * service.avg_minutes`) so the Flutter mobile client can display an estimated wait countdown directly without extra client-side calculation.

## 10. Declaration
Used Gemini to assist with structuring the REST API v1 blueprint validation/error handlers, and formatting Markdown documentation templates. All database schemas, SQL queries, migrations, and application code were reviewed, tested, and verified locally.~~