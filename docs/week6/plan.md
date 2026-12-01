# Week 6 Plan: Analytical Queries & REST API (`BnkQ`)

## 1. Persona-Driven Analytical Questions & Queries

| Persona | Operational / Management Question | SQL / ORM Strategy |
|---|---|---|
| **Jill Royce** (Branch Operations / Teller Supervisor) | How many customers are currently waiting or being served per service category right now? | `GROUP BY service_id, status` with `COUNT(ticket.id)` filtered to today's active queue (`status IN ('waiting', 'serving')`) joined with `Service`. |
| **Jill Royce** (Branch Operations / Teller Supervisor) | What is the average wait time (in minutes) per service type today so I can reassign tellers to bottlenecks? | `AVG(EXTRACT(EPOCH FROM (served_at - created_at)) / 60)` grouped by `service_id` for tickets that have moved past `'waiting'`. |
| **Isabella Roberts** (Customer / Branch Analyst) | Which service lines have the highest completion volume and average service duration across the branch? | `JOIN Ticket` with `Service`, filtering `status = 'completed'`, computing `COUNT(id)` and `AVG(EXTRACT(EPOCH FROM (completed_at - served_at)) / 60)` ordered by volume descending. |
| **Jill Royce** (Branch Operations / Teller Supervisor) | How many tickets has each teller/counter handled today? | `LEFT JOIN Ticket` on `assigned_staff_id` / `counter_id` with `COUNT(ticket.id)` grouped by staff/counter to track workload distribution. |

---

## 2. REST API Endpoints Specification

All endpoints return JSON (`Content-Type: application/json`) and use standard HTTP status codes (`200`, `201`, `400`, `404`, `422`).

| Method | Endpoint | Purpose | Request / Query Params | Success Response | Error Cases |
|---|---|---|---|---|---|
| `GET` | `/api/tickets` | List queue tickets with optional filtering | `?status=waiting&service_id=1` | `200 OK` — `{"tickets": [...], "count": N}` | `400` invalid filter value |
| `POST` | `/api/tickets` | Issue a new queue ticket programmatically | JSON body: `{"customer_name": "...", "service_id": 1}` | `201 Created` — `{"id": ..., "ticket_number": "...", "status": "waiting"}` | `400` missing fields; `404` unknown `service_id` |
| `PATCH` | `/api/tickets/<int