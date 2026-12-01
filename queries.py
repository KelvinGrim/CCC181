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