"""Модель состояний «Запись на приём» (паттерн State: один класс на состояние)."""

from datetime import datetime, timezone

from fastapi import HTTPException

ROLES = ("patient", "registry", "doctor", "system")

STATES = [
    ("new", "Новая", "Заявка создана и ещё не взята в работу регистратурой.", "initial"),
    ("on_review", "На проверке", "Регистратура проверяет данные заявки и возможность приёма.", "normal"),
    ("needs_info", "Требуется уточнение", "Заявка возвращена пациенту на доработку, ожидается ответ.", "normal"),
    ("scheduled", "Время назначено", "Назначены врач и время, готовятся медкарта и подтверждение пациента.", "normal"),
    ("ready", "Готова к приёму", "Медкарта подготовлена и пациент подтвердил визит.", "normal"),
    ("completed", "Приём состоялся", "Приём проведён, врач записал заключение.", "final"),
    ("rejected", "Отказано", "Регистратура отказала в записи.", "final"),
    ("cancelled", "Отменена", "Запись отменена пациентом или регистратурой.", "final"),
    ("expired", "Закрыта по сроку", "Пациент не ответил на запрос уточнения в срок 3 дня.", "final"),
    ("no_show", "Неявка", "Пациент не явился на приём.", "final"),
]
STATUS_CODES = tuple(s[0] for s in STATES)
INITIAL_STATUS = "new"
ACTIVE_STATUSES = ("new", "on_review", "needs_info", "scheduled", "ready")
EDITABLE_FIELDS = ("patient_name", "patient_phone", "specialty", "reason", "preferred_date")


def fail(status_code: int, code: str, detail: str) -> HTTPException:
    return HTTPException(status_code=status_code, detail={"error": code, "detail": detail})


def _blank(value) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


# ---------- Базовый класс и 10 классов состояний ----------


class AppointmentState:
    code = ""
    is_final = False
    actions_by_role: dict[str, tuple[str, ...]] = {}

    def allowed_actions(self, role: str) -> list[str]:
        res = list(self.actions_by_role.get(role, ()))
        if not self.is_final and role in ("patient", "registry"):
            res.append("cancel")
        return res

    def handle(self, appt: dict, action: str, role: str, data: dict) -> tuple[dict, str]:
        if action not in self.allowed_actions(role):
            raise fail(409, "invalid_state", f"действие «{action}» недопустимо в состоянии «{self.code}»")
        if action == "cancel":
            return {}, "cancelled"
        return getattr(self, action)(appt, data)


class NewState(AppointmentState):
    code = "new"
    actions_by_role = {"registry": ("start_review",)}

    def start_review(self, appt: dict, data: dict) -> tuple[dict, str]:
        return {}, "on_review"


class OnReviewState(AppointmentState):
    code = "on_review"
    actions_by_role = {"registry": ("request_info", "reject", "schedule")}

    def request_info(self, appt: dict, data: dict) -> tuple[dict, str]:
        if _blank(data.get("comment")):
            raise fail(422, "condition_failed", "для действия нужен непустой comment")
        return {}, "needs_info"

    def reject(self, appt: dict, data: dict) -> tuple[dict, str]:
        if _blank(data.get("comment")):
            raise fail(422, "condition_failed", "для действия нужен непустой comment")
        return {}, "rejected"

    def schedule(self, appt: dict, data: dict) -> tuple[dict, str]:
        if _blank(data.get("doctor_name")) or data.get("scheduled_at") is None:
            raise fail(422, "condition_failed", "нужны doctor_name и scheduled_at")
        when = data["scheduled_at"]
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        if when <= datetime.now(timezone.utc):
            raise fail(422, "condition_failed", "scheduled_at должно быть позже текущего момента")
        return {
            "doctor_name": data["doctor_name"],
            "scheduled_at": data["scheduled_at"],
            "card_ready": False,
            "patient_confirmed": False,
        }, "scheduled"


class NeedsInfoState(AppointmentState):
    code = "needs_info"
    actions_by_role = {"patient": ("resubmit",), "system": ("expire",)}

    def resubmit(self, appt: dict, data: dict) -> tuple[dict, str]:
        if not any(f in data for f in EDITABLE_FIELDS):
            raise fail(422, "condition_failed", "нужно изменить хотя бы одно поле заявки")
        return {f: data[f] for f in EDITABLE_FIELDS if f in data}, "on_review"

    def expire(self, appt: dict, data: dict) -> tuple[dict, str]:
        return {}, "expired"


class ScheduledState(AppointmentState):
    code = "scheduled"
    actions_by_role = {"registry": ("prepare_card",), "patient": ("confirm_visit",)}

    def prepare_card(self, appt: dict, data: dict) -> tuple[dict, str]:
        if appt["card_ready"]:
            raise fail(422, "condition_failed", "медкарта уже подготовлена")
        return {"card_ready": True}, ("ready" if appt["patient_confirmed"] else "scheduled")

    def confirm_visit(self, appt: dict, data: dict) -> tuple[dict, str]:
        if appt["patient_confirmed"]:
            raise fail(422, "condition_failed", "визит уже подтверждён")
        return {"patient_confirmed": True}, ("ready" if appt["card_ready"] else "scheduled")


class ReadyState(AppointmentState):
    code = "ready"
    actions_by_role = {"doctor": ("complete_visit", "mark_no_show")}

    def complete_visit(self, appt: dict, data: dict) -> tuple[dict, str]:
        if _blank(data.get("conclusion")):
            raise fail(422, "condition_failed", "нужно заполнить conclusion")
        return {"conclusion": data["conclusion"]}, "completed"

    def mark_no_show(self, appt: dict, data: dict) -> tuple[dict, str]:
        return {}, "no_show"


class CompletedState(AppointmentState):
    code = "completed"
    is_final = True


class RejectedState(AppointmentState):
    code = "rejected"
    is_final = True


class CancelledState(AppointmentState):
    code = "cancelled"
    is_final = True


class ExpiredState(AppointmentState):
    code = "expired"
    is_final = True


class NoShowState(AppointmentState):
    code = "no_show"
    is_final = True


STATE_CLASSES = {
    "new": NewState,
    "on_review": OnReviewState,
    "needs_info": NeedsInfoState,
    "scheduled": ScheduledState,
    "ready": ReadyState,
    "completed": CompletedState,
    "rejected": RejectedState,
    "cancelled": CancelledState,
    "expired": ExpiredState,
    "no_show": NoShowState,
}


def get_state(status: str) -> AppointmentState:
    return STATE_CLASSES[status]()


# ---------- Справочная таблица переходов (для проверки графа) ----------


def _row(frm, action, roles, cond, to):
    return {"from": frm, "action": action, "roles": roles, "cond": cond, "to": to}


TRANSITIONS = [
    _row("new", "start_review", ("registry",), "—", "on_review"),
    _row("on_review", "request_info", ("registry",), "указан комментарий", "needs_info"),
    _row("needs_info", "resubmit", ("patient",), "изменено хотя бы одно поле заявки", "on_review"),
    _row("on_review", "reject", ("registry",), "указан комментарий с причиной", "rejected"),
    _row("on_review", "schedule", ("registry",), "заданы doctor_name и scheduled_at", "scheduled"),
    _row("scheduled", "prepare_card", ("registry",), "patient_confirmed = false", "scheduled"),
    _row("scheduled", "prepare_card", ("registry",), "patient_confirmed = true", "ready"),
    _row("scheduled", "confirm_visit", ("patient",), "card_ready = false", "scheduled"),
    _row("scheduled", "confirm_visit", ("patient",), "card_ready = true", "ready"),
    _row("ready", "complete_visit", ("doctor",), "задано заключение conclusion", "completed"),
    _row("ready", "mark_no_show", ("doctor",), "—", "no_show"),
    _row("needs_info", "expire", ("system",), "истёк срок ответа пациента (3 дня)", "expired"),
] + [_row(s, "cancel", ("patient", "registry"), "—", "cancelled") for s in ACTIVE_STATUSES]

ACTION_ROLES: dict[str, set[str]] = {}
for _r in TRANSITIONS:
    ACTION_ROLES.setdefault(_r["action"], set()).update(_r["roles"])


# ---------- Функции для main.py ----------


def available_actions(status: str, role: str) -> list[str]:
    return get_state(status).allowed_actions(role)


def transition(appt: dict, action: str, role: str, data: dict) -> tuple[dict, str]:
    if action not in ACTION_ROLES:
        raise fail(404, "action_not_found", f"неизвестное действие «{action}»")
    if role not in ACTION_ROLES[action]:
        raise fail(403, "forbidden", f"роль «{role}» не может выполнять действие «{action}»")
    state = get_state(appt["status"])
    return state.handle(appt, action, role, data)