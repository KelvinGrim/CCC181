# Week 6 Queries and Verification

## Part 2: Staff Dashboard Join (N+1 Fix)

### Query Count Comparison
- **Before (Week 4 N+1 queries):** `1 + 2N` `SELECT` statements per page load (for example, `11` queries when 5 tickets are active: 1 for tickets + 5 for `user.name` + 5 for `service.name`).
- **After (Week 6 Eager Join):** `1` single `SELECT ... LEFT OUTER JOIN users ... LEFT OUTER JOIN services` query for the active queue (plus 1 query for the service filter dropdown and 1 query for the waiting counts).

### Row-Count Check
- Active tickets in PostgreSQL (`status IN ('waiting', 'called')`): `5` rows
- Rows displayed on `/staff` dashboard: `5` rows
- **Match?** Yes

---

## Part 4: Reports SQL and Verification

### SQL Queries Used

#### 1. Active Queue Join (`get_active_queue`)
```sql
SELECT tickets.*, users.*, services.*
FROM tickets
LEFT OUTER JOIN users ON users.id = tickets.user_id
LEFT OUTER JOIN services ON services.id = tickets.service_id
WHERE tickets.status IN ('waiting', 'called')
ORDER BY tickets.created_at ASC, tickets.id ASC;