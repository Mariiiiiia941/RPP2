"""Подключение к PostgreSQL и описание таблиц (SQLAlchemy 2.x Core, без ORM-классов)."""

import os
from functools import lru_cache

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    MetaData,
    Sequence,
    String,
    Table,
    Text,
    Uuid,
    create_engine,
    text,
)
from sqlalchemy.engine import URL, Engine

STATUS_CODES = (
    "new",
    "on_review",
    "needs_info",
    "scheduled",
    "ready",
    "completed",
    "rejected",
    "cancelled",
    "expired",
    "no_show",
)

metadata = MetaData()

number_seq = Sequence("appointment_number_seq", metadata=metadata)

_status_list = ", ".join(f"'{s}'" for s in STATUS_CODES)

appointments = Table(
    "appointments",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("number", String(20), nullable=False, unique=True),
    Column("status", String(20), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    Column("patient_name", String(200), nullable=False),
    Column("patient_phone", String(30), nullable=False),
    Column("specialty", String(100), nullable=False),
    Column("reason", Text, nullable=False),
    Column("preferred_date", Date, nullable=False),
    Column("doctor_name", String(200)),
    Column("scheduled_at", DateTime(timezone=True)),
    Column("card_ready", Boolean, nullable=False, server_default=text("false")),
    Column("patient_confirmed", Boolean, nullable=False, server_default=text("false")),
    Column("conclusion", Text),
    CheckConstraint(f"status IN ({_status_list})", name="ck_appointments_status"),
    Index("ix_appointments_status", "status"),
)

appointment_history = Table(
    "appointment_history",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("appointment_id", Uuid, ForeignKey("appointments.id"), nullable=False),
    Column("action", String(30), nullable=False),
    Column("from_status", String(20)),
    Column("to_status", String(20), nullable=False),
    Column("actor_role", String(20), nullable=False),
    Column("actor", String(200), nullable=False),
    Column("comment", Text),
    Column("occurred_at", DateTime(timezone=True), nullable=False),
    CheckConstraint(
        f"to_status IN ({_status_list}) AND (from_status IS NULL OR from_status IN ({_status_list}))",
        name="ck_history_statuses",
    ),
    Index("ix_appointment_history_appointment_id", "appointment_id"),
)


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    url = os.getenv("DATABASE_URL")
    if not url:
        url = URL.create(
            "postgresql+psycopg",
            username=os.getenv("POSTGRES_USER", "postgres"),
            password=os.getenv("POSTGRES_PASSWORD", ""),
            host=os.getenv("POSTGRES_HOST", "db"),
            port=int(os.getenv("POSTGRES_PORT", "5432")),
            database=os.getenv("POSTGRES_DB", "appointments"),
        )
    return create_engine(url, pool_pre_ping=True)


def check_db() -> None:
    """Бросает исключение, если БД недоступна."""
    with get_engine().connect() as conn:
        conn.execute(text("SELECT 1"))
        
