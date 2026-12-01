from __future__ import annotations

from datetime import datetime, time, timezone
from sqlalchemy import Numeric, case, cast, func, select, text
from sqlalchemy.orm import joinedload

from models import Service, Ticket, db


def today_start_utc(local_tz: timezone) -> datetime:
    """Return midnight today in `local_tz`, converted to UTC."""
    now_local = datetime.now(local_tz)
    midnight_local = datetime.combine(now_local.date(), time.min, tzinfo=local_tz)
    return midnight_local.astimezone(timezone.utc)


def get_active_queue(service_id: int | None = None):
    """Return active tickets (waiting or called) with eager-loaded user and service."""
    stmt = (
        select(Ticket)
        .options(joinedload(Ticket.user), joinedload(Ticket.service))
        .where(Ticket.status.in_(["waiting", "called"]))
        .order_by(Ticket.created_at.asc(), Ticket.id.asc())
    )
    if service_id is not None:
        stmt = stmt.where(Ticket.service_id == service_id)

    return db.session.scalars(stmt).all()


def get_current_and_next():
    """Return the currently called ticket (if any) and the next waiting ticket."""
    current_stmt = (
        select(Ticket)
        .options(joinedload(Ticket.user), joinedload(Ticket.service))
        .where(Ticket.status == "called")
        .order_by(Ticket.called_at.desc(), Ticket.id.asc())
    )
    next_stmt = (
        select(Ticket)
        .options(joinedload(Ticket.user), joinedload(Ticket.service))
        .where(Ticket.status == "waiting")
        .order_by(Ticket.created_at.asc(), Ticket.id.asc())
    )

    current = db.session.scalars(current_stmt).first()
    up_next = db.session.scalars(next_stmt).first()
    return current, up_next


def waiting_counts_by_service() -> dict[int, int]:
    """Return a {service_id: waiting_count} mapping for waiting tickets."""
    stmt = (
        select(Ticket.service_id, func.count(Ticket.id))
        .where(Ticket.status == "waiting")
        .group_by(Ticket.service_id)
    )
    return dict(db.session.execute(stmt).all())


def service_performance_summary(start_utc: datetime):
    """Return per-service ticket counts and average wait/service times in minutes."""
    avg_wait_expr = func.round(
        cast(
            func.avg(
                func.extract("epoch", Ticket.called_at - Ticket.created_at) / 60.0
            ),
            Numeric,
        ),
        1,
    ).label("avg_wait_minutes")

    avg_service_expr = func.round(
        cast(
            func.avg(
                case(
                    (
                        Ticket.status == "served",
                        func.extract("epoch", Ticket.closed_at - Ticket.called_at) / 60.0,
                    )
                )
            ),
            Numeric,
        ),
        1,
    ).label("avg_service_minutes")

    stmt = (
        select(
            Service.id.label("service_id"),
            Service.name.label("service_name"),
            func.count(Ticket.id).label("total_tickets"),
            func.sum(
                case((Ticket.status == "waiting", 1), else_=0)
            ).label("waiting"),
            func.sum(
                case((Ticket.status == "served", 1), else_=0)
            ).label("served"),
            func.sum(
                case((Ticket.status.in_(["no-show", "left"]), 1), else_=0)
            ).label("abandoned"),
            avg_wait_expr,
            avg_service_expr,
        )
        .outerjoin(
            Ticket,
            (Ticket.service_id == Service.id) & (Ticket.created_at >= start_utc),
        )
        .group_by(Service.id, Service.name)
        .order_by(func.count(Ticket.id).desc(), Service.name.asc())
    )

    return db.session.execute(stmt).mappings().all()

POSITION = text("""
    WITH line AS (
        SELECT id,
                ROW_NUMBER() OVER (PARTITION BY service_id ORDER BY created_at, id) AS position,
                COUNT(*)     OVER (PARTITION BY service_id)                         AS in_line
        FROM tickets
        WHERE status = 'waiting'
    )
    SELECT position, in_line FROM line WHERE id = :ticket_id
""")


def queue_position(ticket_id: int):
    """Return (position, in_line) for a waiting ticket, or (None, None) if not waiting."""
    row = db.session.execute(POSITION, {"ticket_id": ticket_id}).first()
    return (row.position, row.in_line) if row else (None, None)

DAILY_SUMMARY = text("""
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
    LIMIT 7
""")


def daily_summary():
    """Return the last 7 days of ticket counts and served percentages (Manila time)."""
    return db.session.execute(DAILY_SUMMARY).mappings().all()


SERVICES_TODAY = text("""
    SELECT s.name,
           COUNT(t.id) AS tickets,
           AVG(t.called_at - t.created_at) AS avg_wait
    FROM services s
    LEFT JOIN tickets t
           ON t.service_id = s.id
          AND (t.created_at AT TIME ZONE 'Asia/Manila')::date
              = (now() AT TIME ZONE 'Asia/Manila')::date
    GROUP BY s.name
    ORDER BY tickets DESC, s.name
""")


def services_today():
    """Return today's ticket count and average wait interval per service (including 0-ticket services)."""
    return db.session.execute(SERVICES_TODAY).mappings().all()


PEAK_HOURS = text("""
    SELECT EXTRACT(HOUR FROM (created_at AT TIME ZONE 'Asia/Manila'))::int AS hour_of_day,
           COUNT(*) AS total_tickets,
           COUNT(*) FILTER (WHERE status = 'served') AS served_tickets
    FROM tickets
    GROUP BY 1
    HAVING COUNT(*) >= 1
    ORDER BY total_tickets DESC, hour_of_day ASC
    LIMIT 5
""")


def peak_hours_report():
    """Custom staff persona report: busiest banking hours in Philippine time."""
    return db.session.execute(PEAK_HOURS).mappings().all()


LONG_WAIT_SUBQUERY = text("""
    SELECT id
    FROM tickets
    WHERE status = 'waiting'
      AND created_at < now() - (
          SELECT AVG(called_at - created_at)
          FROM tickets
          WHERE called_at IS NOT NULL
      )
""")


def long_waiting_ticket_ids() -> set[int]:
    """Return IDs of waiting tickets that have waited longer than the historical average."""
    return set(db.session.scalars(LONG_WAIT_SUBQUERY).all())

def call_next(service_id: int):
    """Call the oldest waiting ticket for a service. Two staff can never get the same one."""
    stmt = (
        db.select(Ticket)
        .filter_by(service_id=service_id, status="waiting")
        .order_by(Ticket.created_at, Ticket.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    t = db.session.scalars(stmt).first()
    if t is None:
        return None
    t.status = "called"
    t.called_at = db.func.now()
    db.session.commit()
    return t

DAILY_SUMMARY = text("""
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
           ROUND(100.0 * served / NULLIF(joined, 0), 1) AS served_pct
    FROM daily
    ORDER BY day DESC
    LIMIT 7
""")

SERVICES_TODAY = text("""
    SELECT s.name,
           COUNT(t.id) AS tickets,
           AVG(t.called_at - t.created_at) AS avg_wait
    FROM services s
    LEFT JOIN tickets t
           ON t.service_id = s.id
          AND (t.created_at AT TIME ZONE 'Asia/Manila')::date
              = (now() AT TIME ZONE 'Asia/Manila')::date
    GROUP BY s.name
    ORDER BY tickets DESC, s.name
""")

PEAK_HOURS = text("""
    SELECT EXTRACT(HOUR FROM (created_at AT TIME ZONE 'Asia/Manila'))::int AS hour_manila,
           COUNT(*) AS total_tickets,
           COUNT(*) FILTER (WHERE status = 'served') AS served_tickets
    FROM tickets
    GROUP BY 1
    ORDER BY total_tickets DESC, hour_manila ASC
""")
PEAK_HOURS = text("""
    SELECT EXTRACT(HOUR FROM (created_at AT TIME ZONE 'Asia/Manila'))::int AS hour_manila,
           COUNT(*) AS total_tickets,
           COUNT(*) FILTER (WHERE status = 'served') AS served_tickets
    FROM tickets
    GROUP BY 1
    ORDER BY total_tickets DESC, hour_manila ASC
""")


def peak_hours():
    return db.session.execute(PEAK_HOURS).mappings().all()

def daily_summary():
    return db.session.execute(DAILY_SUMMARY).mappings().all()


def services_today():
    return db.session.execute(SERVICES_TODAY).mappings().all()


def peak_hours():
    return db.session.execute(PEAK_HOURS).mappings().all()