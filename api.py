from flask import Blueprint, current_app, request, url_for
from sqlalchemy import func
from sqlalchemy.orm import joinedload
from werkzeug.exceptions import HTTPException

from models import Service, Ticket, User, db
from queries import call_next, queue_position

api = Blueprint("api", __name__, url_prefix="/api/v1")

STATUSES = {"waiting", "called", "served", "no-show", "left"}
NEXT_STATUS = {
    "waiting": {"called", "left"},
    "called": {"served", "no-show", "waiting"},
}


def problem(status: int, title: str, errors: dict | None = None):
    """Uniform JSON error format: {"title": ..., "status": ..., "errors": {...}}."""
    body: dict = {"title": title, "status": status}
    if errors:
        body["errors"] = errors
    return body, status


@api.errorhandler(HTTPException)
def http_error(e: HTTPException):
    return problem(e.code or 500, e.name)


@api.app_errorhandler(404)
@api.app_errorhandler(405)
def routing_error(e: HTTPException):
    if request.path.startswith(api.url_prefix):
        return problem(e.code or 404, e.name)
    return e


@api.errorhandler(Exception)
def server_error(e: Exception):
    db.session.rollback()
    current_app.logger.exception(e)
    return problem(500, "Something went wrong.")


def service_json(s: Service) -> dict:
    return {
        "id": s.id,
        "name": s.name,
        "is_active": s.is_active,
        "avg_minutes": s.avg_minutes,
        "notice": s.notice,
    }


def ticket_json(t: Ticket) -> dict:
    position, in_line = queue_position(t.id)
    return {
        "id": t.id,
        "status": t.status,
        "is_priority": t.is_priority,
        "service_id": t.service_id,
        "service": t.service.name,
        "customer_name": t.user.name,
        "position": position,
        "in_line": in_line,
        "created_at": t.created_at.isoformat(),
        "called_at": t.called_at.isoformat() if t.called_at else None,
        "closed_at": t.closed_at.isoformat() if t.closed_at else None,
    }


@api.get("/services")
def list_services():
    include_inactive = request.args.get("include_inactive") == "1"
    stmt = db.select(Service).order_by(Service.name.asc(), Service.id.asc())
    if not include_inactive:
        stmt = stmt.filter_by(is_active=True)
    return [service_json(s) for s in db.session.scalars(stmt)]


@api.get("/tickets")
def list_tickets():
    status = request.args.get("status", "waiting")
    if status not in STATUSES:
        return problem(400, f"Unknown status '{status}'.")

    raw_limit = request.args.get("limit", default=20, type=int)
    raw_offset = request.args.get("offset", default=0, type=int)
    if raw_limit is None or raw_offset is None:
        return problem(400, "limit and offset must be integers.")

    limit = min(max(raw_limit, 1), 100)
    offset = max(raw_offset, 0)

    base = (
        db.select(Ticket)
        .options(joinedload(Ticket.user), joinedload(Ticket.service))
        .filter_by(status=status)
    )
    service_id = request.args.get("service_id", type=int)
    if service_id is not None:
        base = base.filter_by(service_id=service_id)

    count_stmt = db.select(func.count(Ticket.id)).filter_by(status=status)
    if service_id is not None:
        count_stmt = count_stmt.filter_by(service_id=service_id)
    total = db.session.scalar(count_stmt) or 0

    items = db.session.scalars(
        base.order_by(Ticket.created_at.asc(), Ticket.id.asc())
        .limit(limit)
        .offset(offset)
    ).all()

    return {
        "items": [ticket_json(t) for t in items],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@api.get("/tickets/<int:ticket_id>")
def get_ticket(ticket_id: int):
    t = db.get_or_404(Ticket, ticket_id)
    return ticket_json(t)


def validate_ticket(data: dict) -> dict[str, str]:
    errors: dict[str, str] = {}
    name = data.get("name")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 100:
        errors["name"] = "Required, up to 100 characters."

    email = data.get("email")
    if (
        not isinstance(email, str)
        or "@" not in email
        or len(email.strip()) > 120
        or len(email.strip()) < 3
    ):
        errors["email"] = "Enter a valid email address."

    sid = data.get("service_id")
    if not isinstance(sid, int) or isinstance(sid, bool):
        errors["service_id"] = "Required integer."
    else:
        s = db.session.get(Service, sid)
        if s is None or not s.is_active:
            errors["service_id"] = "No active service with this ID."

    is_priority = data.get("is_priority", False)
    if not isinstance(is_priority, bool):
        errors["is_priority"] = "Must be a boolean (true or false)."

    return errors


@api.post("/tickets")
def create_ticket():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return problem(400, "Body must be a JSON object.")

    errors = validate_ticket(data)
    if errors:
        return problem(422, "Invalid ticket.", errors)

    email = data["email"].strip().lower()
    user = db.session.scalar(db.select(User).filter_by(email=email))
    if user is None:
        user = User(name=data["name"].strip(), email=email)
        db.session.add(user)

    t = Ticket(
        user=user,
        service_id=data["service_id"],
        is_priority=data.get("is_priority", False),
    )
    db.session.add(t)
    db.session.commit()

    return (
        ticket_json(t),
        201,
        {"Location": url_for("api.get_ticket", ticket_id=t.id)},
    )


@api.patch("/tickets/<int:ticket_id>")
def update_ticket(ticket_id: int):
    t = db.get_or_404(Ticket, ticket_id)
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or "status" not in data:
        return problem(422, "Invalid change.", {"status": "Required."})

    new_status = data["status"]
    if new_status not in STATUSES:
        return problem(
            422,
            "Invalid change.",
            {"status": f"Must be one of {sorted(STATUSES)}."},
        )

    if new_status not in NEXT_STATUS.get(t.status, set()):
        return problem(409, f"Cannot go from '{t.status}' to '{new_status}'.")

    t.status = new_status
    if new_status == "called":
        t.called_at = func.now()
        t.closed_at = None
    elif new_status == "waiting":
        t.closed_at = None
    elif new_status in {"served", "no-show", "left"}:
        t.closed_at = func.now()

    db.session.commit()
    return ticket_json(t)


@api.delete("/tickets/<int:ticket_id>")
def delete_ticket(ticket_id: int):
    t = db.get_or_404(Ticket, ticket_id)
    db.session.delete(t)
    db.session.commit()
    return "", 204


@api.post("/services/<int:service_id>/call-next")
def api_call_next(service_id: int):
    db.get_or_404(Service, service_id)
    t = call_next(service_id)
    if t is None:
        return problem(409, "No one is waiting for this service.")
    return ticket_json(t)


@api.get("/priority-tickets")
def list_priority_tickets():
    stmt = (
        db.select(Ticket)
        .options(joinedload(Ticket.user), joinedload(Ticket.service))
        .where(Ticket.is_priority.is_(True), Ticket.status.in_(["waiting", "called"]))
        .order_by(Ticket.created_at.asc(), Ticket.id.asc())
    )
    items = db.session.scalars(stmt).all()
    return {"items": [ticket_json(t) for t in items], "total": len(items)}


@api.patch("/tickets/<int:ticket_id>/priority")
def update_ticket_priority(ticket_id: int):
    t = db.get_or_404(Ticket, ticket_id)
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not isinstance(data.get("is_priority"), bool):
        return problem(
            422,
            "Invalid priority update.",
            {"is_priority": "Required boolean (true or false)."},
        )
    if t.status not in {"waiting", "called"}:
        return problem(409, f"Cannot change priority on a '{t.status}' ticket.")

    t.is_priority = data["is_priority"]
    db.session.commit()
    return ticket_json(t)


@api.patch("/services/<int:service_id>")
def update_service(service_id: int):
    s = db.get_or_404(Service, service_id)
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return problem(400, "Body must be a JSON object.")

    errors: dict[str, str] = {}
    if "is_active" in data:
        if not isinstance(data["is_active"], bool):
            errors["is_active"] = "Must be a boolean."
        else:
            s.is_active = data["is_active"]

    if "notice" in data:
        if data["notice"] is not None and not isinstance(data["notice"], str):
            errors["notice"] = "Must be a string or null."
        else:
            s.notice = data["notice"].strip() if isinstance(data["notice"], str) else None

    if "avg_minutes" in data:
        if (
            not isinstance(data["avg_minutes"], int)
            or isinstance(data["avg_minutes"], bool)
            or data["avg_minutes"] <= 0
        ):
            errors["avg_minutes"] = "Must be a positive integer."
        else:
            s.avg_minutes = data["avg_minutes"]

    if errors:
        return problem(422, "Invalid service update.", errors)

    db.session.commit()
    return service_json(s)