# Week 6 Queries and Verification

## Part 2: Staff Dashboard Join (N+1 Fix)

### Query Count Comparison
* **Before (Week 4 N+1 queries):** `1 + 2N` `SELECT` statements per page load (1 query for tickets, plus 2 extra `SELECT` queries per ticket to fetch `user.name` and `service.name`).
* **After (Week 6 Eager Join):** `1` single `SELECT ... LEFT OUTER JOIN users ... LEFT OUTER JOIN services` query for the active queue (plus 1 query for active services and 1 query for the summary table).

### Row-Count Check
* Active tickets in PostgreSQL (`status IN ('waiting', 'called')`): `X` rows
* Rows displayed on `/staff` dashboard: `X` rows
* **Match?** Yes

---

## Part 4: Reports Verification (Expected vs. Actual)

| Query | Expected (by hand) | Actual | Match? |
| --- | --- | --- | --- |
| Daily summary, today | | | |
| Today by service | | | |
| Persona report | | | |