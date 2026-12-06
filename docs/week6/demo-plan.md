# Week 6 Initial Presentation Plan (7 Minutes)

**Presenter:** Kelvin Chris Sanchez Gomez  
**Application:** BnkQ — Banking Branch Queue Management System  
**Date:** Wednesday, December 2, 2026  

## Presentation Timeline & Script

| Time | Part | Live Actions & Talking Points |
| --- | --- | --- |
| **0:00 – 1:00**<br>(1 min) | **Problem** | • **Context:** Introduce BnkQ, designed for local Philippine bank branches (`Asia/Manila`) experiencing lobby congestion and uneven teller queues.<br>• **Personas:** Briefly introduce the regular/priority customer persona and the branch teller/manager persona.<br>• **MVP Goal:** Show how Week 6 eliminates N+1 slowdowns, enforces safe concurrency, and exposes a JSON REST API (`/api/v1`) for upcoming mobile integration. |
| **1:00 – 3:00**<br>(2 min) | **User flow** | • **Mobile Viewport:** Open Chrome DevTools (`390×844` phone width) and join a service queue (e.g., Deposits & Withdrawals) as a customer.<br>• **My Place:** Show the live ticket screen displaying `"You are number X of Y in line"` powered by the PostgreSQL window function.<br>• **Staff Dashboard:** Switch to `/staff`, point out the single-query 3-table join and `"Waiting long"` badge, then click **Call next** and mark the ticket as **Served**. |
| **3:00 – 4:00**<br>(1 min) | **Data** | • **Database & ERD:** Briefly show the 3-table schema (`users`, `services`, `tickets`) and run a quick `SELECT` in `psql` proving persistence.<br>• **Reports Page:** Navigate to `/staff/reports` and highlight the 7-day summary (`WITH` CTE + `FILTER`), today's service breakdown (`LEFT JOIN` keeping zero-ticket services), and Peak Banking Hours (`Asia/Manila`). |
| **4:00 – 6:00**<br>(2 min) | **API** | • **Automated Suite:** Run the 20-request `BnkQ REST API v1` Postman collection (`npx newman run docs/week6/bnkq.postman_collection.json`) showing all 39 assertions passing (`0 failed`).<br>• **Live Error Handling:** Send one intentional invalid request (e.g., `POST /api/v1/tickets` with a bad email returning `422`, or serving a `waiting` ticket returning `409`) to demonstrate the uniform JSON error envelope. |
| **6:00 – 7:00**<br>(1 min) | **Code** | • **Concurrency Safety:** Open `queries.py` and explain `call_next()` using `.with_for_update(skip_locked=True)` (`FOR UPDATE SKIP LOCKED`).<br>• **API Architecture:** Briefly show `api.py` (blueprint routing, `NEXT` state machine, and centralized `problem()` error handler) and `docs/api.md`. |

---

## Pre-Demo & Failure Plan

1. **10 Minutes Before Presenting:**
   - Start Docker Desktop and verify PostgreSQL is healthy: `docker compose up -d && docker compose ps`
   - Ensure migrations and seed data are fresh, and clear any leftover `waiting` tickets so the Postman collection runs cleanly.
   - Start Flask (`flask --app app run`) and keep three tabs ready: **Customer Join (mobile view)**, **`/staff` & `/staff/reports`**, and **Postman / Terminal**.
2. **If Live Execution Stalls:**
   - Switch immediately to the verified screenshots in `docs/week6/screenshots/` (`staff-dashboard.png`, `my-place.png`, `reports.png`, `api-success-error.png`, `postman-runner.png`) and `docs/week6/test-output.txt`.

---

## Practised Q&A Answers

* **Data (Why these tables and keys? What happens on delete?):**  
  `users`, `services`, and `tickets` normalize customer details, banking service lines, and individual queue entries without redundant data. Both `tickets.user_id` and `tickets.service_id` use `ON DELETE RESTRICT` so historical queue records cannot be orphaned if someone tries to delete an active user or service, while `DELETE /api/v1/tickets/{id}` removes only a mistaken ticket row.

* **Queries (Walk me through this join. Where is your index used?):**  
  `/staff` joins `tickets`, `users`, and `services` in a single query (`1 + 2N` queries reduced to `1`), ordered by `is_priority DESC, created_at, id` so `id` breaks timestamp ties deterministically. PostgreSQL uses the partial composite index `ix_tickets_waiting` on `(service_id, created_at) WHERE status = 'waiting'` for active queue lookups and `call_next()`, keeping the index small by excluding closed tickets.

* **Concurrency (What if two users do this at the same moment?):**  
  If two tellers press **Call next** simultaneously for the same service, `SELECT ... FOR UPDATE SKIP LOCKED` locks the oldest waiting row for the first transaction and immediately skips that locked row for the second transaction, assigning the next customer in line instead of double-calling the same person.

* **API design (Why this status code? Why PATCH and not PUT?):**  
  `201 Created` (with a `Location` header) indicates a newly created ticket; `422 Unprocessable Entity` returns field-level validation errors on valid JSON; `409 Conflict` blocks invalid state transitions (like marking a `waiting` ticket `served` before calling it); `204 No Content` confirms deletion. `PATCH` is used rather than `PUT` because clients modify partial fields (`status`, `is_priority`, or `notice`) rather than replacing the entire resource.

* **Validation (What stops bad data if someone skips your form?):**  
  All input validation lives on the server in `api.py` (checking types, string lengths, email format, active `service_id`, and the `NEXT` status state machine) backed by PostgreSQL `CHECK` constraints (`ck_tickets_status`, `ck_tickets_closed_matches_status`), so direct Postman or mobile requests cannot bypass the rules.

* **Process (Show the issue, branch and pull request for this feature):**  
  Tracked in the Week 6 GitHub issue, built incrementally across Checkpoints 1–10 on `feature/week6-api`, reviewed via Pull Request into `main`, and tagged `week6`.