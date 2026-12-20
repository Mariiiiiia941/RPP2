"""Pydantic-схемы запросов и ответов."""

import uuid
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class AppointmentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    patient_name: str = Field(min_length=1, max_length=200)
    patient_phone: str = Field(min_length=5, max_length=30)
    specialty: str = Field(min_length=1, max_length=100)
    reason: str = Field(min_length=1)
    preferred_date: date

    @field_validator("preferred_date")
    @classmethod
    def not_in_past(cls, value: date) -> date:
        if value < date.today():
            raise ValueError("preferred_date не может быть в прошлом")
        return value


class ActionRequest(BaseModel):
    """Тело действия: комментарий и изменяемые поля сущности."""

    model_config = ConfigDict(extra="forbid")

    comment: str | None = None
    # поля для resubmit
    patient_name: str | None = Field(default=None, min_length=1, max_length=200)
    patient_phone: str | None = Field(default=None, min_length=5, max_length=30)
    specialty: str | None = Field(default=None, min_length=1, max_length=100)
    reason: str | None = Field(default=None, min_length=1)
    preferred_date: date | None = None
    # поля для schedule
    doctor_name: str | None = Field(default=None, max_length=200)
    scheduled_at: datetime | None = None
    # поле для complete_visit
    conclusion: str | None = None


class AppointmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    number: str
    status: str
    created_at: datetime
    updated_at: datetime
    patient_name: str
    patient_phone: str
    specialty: str
    reason: str
    preferred_date: date
    doctor_name: str | None
    scheduled_at: datetime | None
    card_ready: bool
    patient_confirmed: bool
    conclusion: str | None


class AppointmentList(BaseModel):
    items: list[AppointmentOut]
    total: int
    limit: int
    offset: int


class AvailableActions(BaseModel):
    status: str
    role: str
    actions: list[str]


class HistoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    appointment_id: uuid.UUID
    action: str
    from_status: str | None
    to_status: str
    actor_role: str
    actor: str
    comment: str | None
    occurred_at: datetime
