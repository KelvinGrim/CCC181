# Week 6 Indexes & `EXPLAIN ANALYZE`

## Dataset
Seeded **20,000 historical tickets** into `tickets` using `generate_series(1, 20000)` across `service_id` 1–3 and ran `ANALYZE tickets;` so the PostgreSQL query planner used realistic table statistics.

## Indexes Added (`models.py`)
1. `ix_tickets_service_status_created` on `(service_id, status, created_at)` — supports the staff dashboard queue (`WHERE service_id = ? AND status = 'waiting' ORDER BY created_at`), `call_next()`, and `queue_position()` window partitions.
2. `ix_tickets_created_at` on `(created_at)` — supports date-range scans in `/staff/reports` and recent-ticket ordering.
3. `ix_tickets_user_created` on `(user_id, created_at)` — supports customer ticket history lookups ordered by timestamp.

## Before vs. After Comparison

| Query | Scan Type (Before) | Execution Time (Before) | Scan Type (After) | Execution Time (After) |
| :--- | :--- | :--- | :--- | :--- |
| **A. Active Queue (`service_id`, `status`, `created_at`)** | `Seq Scan on tickets` + `Sort` (192 buffers) | `1.750 ms` | `Index Scan using ix_tickets_service_status_created` + `Incremental Sort` (18 buffers) | `0.579 ms` |
| **B. 7-Day Report (`created_at >= ...`)** | `Seq Scan on tickets` (186 buffers) | `3.748 ms` | `Index Scan using ix_tickets_created_at` (63 buffers) | `1.443 ms` |
| **C. Customer Tickets (`user_id = 1`)** | `Seq Scan on tickets` + `Sort` (189 buffers) | `3.871 ms` | `Index Scan Backward using ix_tickets_created_at` (3 buffers) | `0.056 ms` |



## Raw `EXPLAIN (ANALYZE, BUFFERS)` Output

**Query A - Before**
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


**Query A — After**
``` 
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

**Query B — Before**
``` 
HashAggregate  (cost=561.31..561.34 rows=3 width=12) (actual time=3.651..3.652 rows=3 loops=1)
  Group Key: service_id
  Batches: 1  Memory Usage: 24kB
  Buffers: shared hit=186
  ->  Seq Scan on tickets  (cost=0.00..536.09 rows=5044 width=4) (actual time=0.012..3.079 rows=5044 loops=1)
        Filter: (created_at >= (now() - '7 days'::interval))
        Rows Removed by Filter: 14961
        Buffers: shared hit=186
Planning Time: 1.532 ms
Execution Time: 3.748 ms
```

**Query B — After**
``` 
HashAggregate  (cost=223.22..223.25 rows=3 width=12) (actual time=1.287..1.288 rows=3 loops=1)
  Group Key: service_id
  Batches: 1  Memory Usage: 24kB
  Buffers: shared hit=47 read=16
  ->  Index Scan using ix_tickets_created_at on tickets  (cost=0.29..198.12 rows=5019 width=4) (actual time=0.093..0.792 rows=5019 loops=1)
        Index Cond: (created_at >= (now() - '7 days'::interval))
        Buffers: shared hit=47 read=16
Planning Time: 0.814 ms
Execution Time: 1.443 ms
```
**Query C — Before**

```
Limit  (cost=868.32..868.35 rows=10 width=23) (actual time=3.753..3.755 rows=10 loops=1)
  Buffers: shared hit=189
  ->  Sort  (cost=868.32..918.33 rows=20003 width=23) (actual time=3.751..3.752 rows=10 loops=1)
        Sort Key: created_at DESC
        Sort Method: top-N heapsort  Memory: 25kB
        Buffers: shared hit=189
        ->  Seq Scan on tickets  (cost=0.00..436.06 rows=20003 width=23) (actual time=0.009..1.893 rows=20003 loops=1)
              Filter: (user_id = 1)
              Rows Removed by Filter: 2
              Buffers: shared hit=186
Planning Time: 0.297 ms
Execution Time: 3.871 ms
```

**Query C — After**
```
Limit  (cost=0.29..0.67 rows=10 width=23) (actual time=0.019..0.023 rows=10 loops=1)
  Buffers: shared hit=3
  ->  Index Scan Backward using ix_tickets_created_at on tickets  (cost=0.29..767.38 rows=20003 width=23) (actual time=0.018..0.021 rows=10 loops=1)
        Filter: (user_id = 1)
        Buffers: shared hit=3
Planning Time: 0.424 ms
Execution Time: 0.056 ms
```
