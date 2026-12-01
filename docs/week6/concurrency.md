# Week 6 Concurrency & Transaction Safety

## Two-Terminal `psql` Test

### 1. `FOR UPDATE` (Blocking Lock)
* **Terminal 1** started a transaction and locked the oldest waiting ticket for `service_id = 1` using `FOR UPDATE`.
* **Terminal 2** executed the same `SELECT ... FOR UPDATE` and **blocked (waited)** until Terminal 1 executed `COMMIT;`.
* **Takeaway:** Prevents two tellers from calling the same ticket, but forces the second teller's request to stall until the first transaction finishes.

```text
-- Terminal 1
bnkq=# BEGIN;
BEGIN
bnkq=*# SELECT id FROM tickets WHERE service_id = 1 AND status = 'waiting' ORDER BY created_at, id LIMIT 1 FOR UPDATE;
 id 
----
 <FIRST_ID>
(1 row)

bnkq=*# COMMIT;
COMMIT

-- Terminal 2 (waited until Terminal 1 committed)
bnkq=# BEGIN;
BEGIN
bnkq=*# SELECT id FROM tickets WHERE service_id = 1 AND status = 'waiting' ORDER BY created_at, id LIMIT 1 FOR UPDATE;
 id 
----
 <FIRST_ID>
(1 row)

bnkq=*# COMMIT;
COMMIT

```
### 2.` FOR UPDATE SKIP LOCKED `(Non-Blocking Row Lock)

* **What happened**: Terminal 1 started a transaction and locked ticket 36 using FOR UPDATE SKIP LOCKED. When Terminal 2 ran the exact same query in a second session while Terminal 1's transaction was still open, Terminal 2 did not wait—it skipped locked row 36 and immediately returned the next waiting ticket (37).

* **Takeaway**: Two tellers clicking Call next at the exact same moment receive two distinct customers (36 and 37) with zero blocking.

```-- Terminal 1
bnkq=# BEGIN;
BEGIN
bnkq=*# SELECT id FROM tickets WHERE service_id = 1 AND status = 'waiting' ORDER BY created_at, id LIMIT 1 FOR UPDATE SKIP LOCKED;
 id 
----
 36
(1 row)

-- Terminal 2 (returned immediately without waiting)
bnkq=# BEGIN;
BEGIN
bnkq=*# SELECT id FROM tickets WHERE service_id = 1 AND status = 'waiting' ORDER BY created_at, id LIMIT 1 FOR UPDATE SKIP LOCKED;
 id 
----
 37
(1 row)

-- Commit both transactions
bnkq=*# COMMIT;
COMMIT
```

### Race Condition in BnkQ (Banking Setting)

* **Scenario 1 — Concurrent "Call next" by Two Tellers:**
  Two tellers serving *Deposit / Withdrawal* (`service_id = 1`) click **Call next** at the exact same millisecond while ticket `#36` is at the front of the queue. Without row locking, both requests read ticket `#36` as `status = 'waiting'` and call the same customer to two different windows.
  * **Prevention (`FOR UPDATE SKIP LOCKED`):** `call_next()` in `queries.py` executes `SELECT ... WHERE service_id = :id AND status = 'waiting' ORDER BY created_at, id LIMIT 1 FOR UPDATE SKIP LOCKED` inside a database transaction. PostgreSQL locks ticket `#36` until `db.session.commit()`, causing the second teller's transaction to skip `#36` immediately and claim the next waiting ticket (`#37`) with zero blocking.

* **Scenario 2 — Simultaneous Join Requests with the Same Email:**
  A customer double-clicks the join button (or submits from two browser tabs at the same time) using a new email address. Without a database-level constraint, both requests pass application-level checks and insert duplicate user rows.
  * **Prevention (`UNIQUE` Constraint on `users.email`):** The `users.email` column enforces uniqueness at the PostgreSQL level, guaranteeing only one user record is created even under concurrent inserts.