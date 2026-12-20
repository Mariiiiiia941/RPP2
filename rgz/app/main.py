"""FastAPI-приложение «Запись к врачу»."""

import uuid
from datetime import datetime, timezone

from fastapi import Depends, FastAPI, Header, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import func, insert, select, update
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import db, fsm
from app.schemas import (
    ActionRequest,
    AppointmentCreate,
    AppointmentList,
    AppointmentOut,
    AvailableActions,
    HistoryOut,
)

app = FastAPI(title="Запись к врачу", version="1.0.0")

# ---------- единый формат ошибок ----------


@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException):
    if isinstance(exc.detail, dict) and "error" in exc.detail:
        body = exc.detail
    else:
        code = "not_found" if exc.status_code == 404 else "http_error"
        body = {"error": code, "detail": str(exc.detail)}
    return JSONResponse(status_code=exc.status_code, content=body)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    parts = []
    for err in exc.errors():
        where = ".".join(str(p) for p in err["loc"])
        parts.append(f"{where}: {err['msg']}")
    return JSONResponse(
        status_code=422, content={"error": "validation_error", "detail": "; ".join(parts)}
    )


# ---------- вспомогательные функции ----------


def get_role(x_role: str = Header(...)) -> str:
    if x_role not in fsm.ROLES:
        raise fsm.fail(403, "forbidden", f"неизвестная роль «{x_role}»")
    return x_role


def get_actor(x_actor: str = Header(...)) -> str:
    return x_actor


def _row_or_404(conn, appointment_id: uuid.UUID, lock: bool = False):
    query = select(db.appointments).where(db.appointments.c.id == appointment_id)
    if lock:
        query = query.with_for_update()
    row = conn.execute(query).mappings().first()
    if row is None:
        raise fsm.fail(404, "not_found", "запись на приём не найдена")
    return row


def _add_history(conn, appointment_id, action, from_status, to_status, role, actor, comment, now):
    conn.execute(
        insert(db.appointment_history).values(
            id=uuid.uuid4(),
            appointment_id=appointment_id,
            action=action,
            from_status=from_status,
            to_status=to_status,
            actor_role=role,
            actor=actor,
            comment=comment,
            occurred_at=now,
        )
    )


# ---------- эндпоинты ----------


@app.get("/health")
def health():
    try:
        db.check_db()
    except Exception:
        return JSONResponse(status_code=503, content={"status": "error", "db": "unavailable"})
    return {"status": "ok", "db": "ok"}


@app.post("/api/v1/appointments", status_code=201, response_model=AppointmentOut)
def create_appointment(
    body: AppointmentCreate, role: str = Depends(get_role), actor: str = Depends(get_actor)
):
    if role not in ("patient", "registry"):
        raise fsm.fail(403, "forbidden", "создавать запись могут patient и registry")
    now = datetime.now(timezone.utc)
    new_id = uuid.uuid4()
    with db.get_engine().begin() as conn:
        seq = conn.execute(select(db.number_seq.next_value())).scalar_one()
        conn.execute(
            insert(db.appointments).values(
                id=new_id,
                number=f"APT-{seq:06d}",
                status=fsm.INITIAL_STATUS,
                created_at=now,
                updated_at=now,
                **body.model_dump(),
            )
        )
        _add_history(conn, new_id, "create", None, fsm.INITIAL_STATUS, role, actor, None, now)
        return _row_or_404(conn, new_id)


@app.get("/api/v1/appointments", response_model=AppointmentList)
def list_appointments(
    status: list[str] | None = Query(default=None),
    created_from: datetime | None = None,
    created_to: datetime | None = None,
    specialty: str | None = None,
    doctor_name: str | None = None,
    patient_phone: str | None = None,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
):
    t = db.appointments
    conditions = []
    if status:
        unknown = [s for s in status if s not in fsm.STATUS_CODES]
        if unknown:
            raise fsm.fail(422, "validation_error", f"неизвестный status: {', '.join(unknown)}")
        conditions.append(t.c.status.in_(status))
    if created_from:
        conditions.append(t.c.created_at >= created_from)
    if created_to:
        conditions.append(t.c.created_at <= created_to)
    if specialty:
        conditions.append(t.c.specialty == specialty)
    if doctor_name:
        conditions.append(t.c.doctor_name == doctor_name)
    if patient_phone:
        conditions.append(t.c.patient_phone == patient_phone)
    with db.get_engine().connect() as conn:
        total = conn.execute(select(func.count()).select_from(t).where(*conditions)).scalar_one()
        rows = (
            conn.execute(
                select(t).where(*conditions).order_by(t.c.created_at.desc()).limit(limit).offset(offset)
            )
            .mappings()
            .all()
        )
    return {"items": rows, "total": total, "limit": limit, "offset": offset}


@app.get("/api/v1/appointments/{appointment_id}", response_model=AppointmentOut)
def get_appointment(appointment_id: uuid.UUID):
    with db.get_engine().connect() as conn:
        return _row_or_404(conn, appointment_id)


@app.get("/api/v1/appointments/{appointment_id}/actions", response_model=AvailableActions)
def get_actions(appointment_id: uuid.UUID, role: str = Depends(get_role)):
    with db.get_engine().connect() as conn:
        row = _row_or_404(conn, appointment_id)
    return {"status": row["status"], "role": role, "actions": fsm.available_actions(row["status"], role)}


@app.post("/api/v1/appointments/{appointment_id}/actions/{action}", response_model=AppointmentOut)
def run_action(
    appointment_id: uuid.UUID,
    action: str,
    body: ActionRequest,
    role: str = Depends(get_role),
    actor: str = Depends(get_actor),
):
    data = body.model_dump(exclude_none=True)
    now = datetime.now(timezone.utc)
    # одна транзакция: поля, статус и запись истории
    with db.get_engine().begin() as conn:
        row = _row_or_404(conn, appointment_id, lock=True)
        changes, new_status = fsm.transition(dict(row), action, role, data)
        conn.execute(
            update(db.appointments)
            .where(db.appointments.c.id == appointment_id)
            .values(**changes, status=new_status, updated_at=now)
        )
        _add_history(
            conn, appointment_id, action, row["status"], new_status, role, actor,
            data.get("comment"), now,
        )
        return _row_or_404(conn, appointment_id)


@app.get("/api/v1/appointments/{appointment_id}/history", response_model=list[HistoryOut])
def get_history(appointment_id: uuid.UUID):
    h = db.appointment_history
    with db.get_engine().connect() as conn:
        _row_or_404(conn, appointment_id)
        return (
            conn.execute(
                select(h).where(h.c.appointment_id == appointment_id).order_by(h.c.occurred_at, h.c.id)
            )
            .mappings()
            .all()
        )
