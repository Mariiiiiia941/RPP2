from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app import db, fsm
from app.main import app

client = TestClient(app)

PATIENT = {"X-Role": "patient", "X-Actor": "ivanov"}
REGISTRY = {"X-Role": "registry", "X-Actor": "petrova"}
DOCTOR = {"X-Role": "doctor", "X-Actor": "sidorov"}
BASE = "/api/v1/appointments"


def payload(**extra):
    data = {
        "patient_name": "Иванов Иван",
        "patient_phone": "+79130000000",
        "specialty": "therapist",
        "reason": "Боль в горле",
        "preferred_date": (date.today() + timedelta(days=3)).isoformat(),
    }
    data.update(extra)
    return data


def create(**extra):
    resp = client.post(BASE, json=payload(**extra), headers=PATIENT)
    assert resp.status_code == 201, resp.text
    return resp.json()


def act(appt_id, action, headers, **body):
    return client.post(f"{BASE}/{appt_id}/actions/{action}", json=body, headers=headers)


def future():
    return (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()


def test_status_codes_match_between_db_and_fsm():
    assert set(db.STATUS_CODES) == set(fsm.STATUS_CODES)


def test_health_ok():
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "db": "ok"}


def test_health_503_when_db_down(monkeypatch):
    def broken():
        raise RuntimeError("db down")

    monkeypatch.setattr(db, "check_db", broken)
    assert client.get("/health").status_code == 503


def test_create_appointment_writes_history():
    appt = create()
    assert appt["status"] == "WRONG"
    assert appt["number"].startswith("APT-")
    history = client.get(f"{BASE}/{appt['id']}/history").json()
    assert len(history) == 1
    assert history[0]["action"] == "create"
    assert history[0]["from_status"] is None
    assert history[0]["to_status"] == "new"


def test_create_validation_error_has_unified_format():
    resp = client.post(BASE, json=payload(patient_name=""), headers=PATIENT)
    assert resp.status_code == 422
    body = resp.json()
    assert body["error"] == "validation_error"
    assert "detail" in body


def test_unknown_appointment_returns_404():
    resp = client.get(f"{BASE}/00000000-0000-0000-0000-000000000000")
    assert resp.status_code == 404
    assert resp.json()["error"] == "not_found"


def test_action_changes_status_and_history():
    appt = create()
    resp = act(appt["id"], "start_review", REGISTRY)
    assert resp.status_code == 200
    assert resp.json()["status"] == "on_review"
    history = client.get(f"{BASE}/{appt['id']}/history").json()
    assert [h["action"] for h in history] == ["create", "start_review"]
    assert history[1]["from_status"] == "new"
    assert history[1]["actor_role"] == "registry"


def test_forbidden_role_returns_403():
    appt = create()
    resp = act(appt["id"], "start_review", PATIENT)
    assert resp.status_code == 403
    assert resp.json()["error"] == "forbidden"


def test_invalid_state_returns_409():
    appt = create()
    resp = act(appt["id"], "complete_visit", DOCTOR, conclusion="ОРВИ")
    assert resp.status_code == 409
    assert resp.json()["error"] == "invalid_state"


def test_condition_failed_returns_422():
    appt = create()
    act(appt["id"], "start_review", REGISTRY)
    past = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    resp = act(appt["id"], "schedule", REGISTRY, doctor_name="Сидоров В.В.", scheduled_at=past)
    assert resp.status_code == 422
    assert resp.json()["error"] == "condition_failed"
    assert client.get(f"{BASE}/{appt['id']}").json()["status"] == "on_review"


def test_return_for_rework_and_resubmit():
    appt = create()
    act(appt["id"], "start_review", REGISTRY)
    assert act(appt["id"], "request_info", REGISTRY).status_code == 422  # нужен комментарий
    assert act(appt["id"], "request_info", REGISTRY, comment="Уточните телефон").status_code == 200
    resp = act(appt["id"], "resubmit", PATIENT, patient_phone="+79139999999")
    assert resp.status_code == 200
    assert resp.json()["status"] == "on_review"
    assert resp.json()["patient_phone"] == "+79139999999"


def test_full_flow_with_parallel_branches():
    appt = create()
    i = appt["id"]
    act(i, "start_review", REGISTRY)
    resp = act(i, "schedule", REGISTRY, doctor_name="Сидоров В.В.", scheduled_at=future())
    assert resp.json()["status"] == "scheduled"
    # ветка 1: регистратура готовит медкарту, статус не меняется
    resp = act(i, "prepare_card", REGISTRY)
    assert resp.json()["status"] == "scheduled"
    assert resp.json()["card_ready"] is True
    # ветка 2: пациент подтверждает визит, обе ветки завершены
    resp = act(i, "confirm_visit", PATIENT)
    assert resp.json()["status"] == "ready"
    resp = act(i, "complete_visit", DOCTOR, conclusion="ОРВИ, назначено лечение")
    assert resp.json()["status"] == "completed"
    # из конечного состояния переходов нет
    assert act(i, "cancel", PATIENT).status_code == 409
    assert client.get(f"{BASE}/{i}/actions", headers=DOCTOR).json()["actions"] == []


def test_available_actions_for_role():
    appt = create()
    resp = client.get(f"{BASE}/{appt['id']}/actions", headers=REGISTRY)
    assert resp.status_code == 200
    assert set(resp.json()["actions"]) == {"start_review", "cancel"}


def test_list_filters_and_pagination():
    a = create(specialty="cardiologist-test")
    b = create(specialty="cardiologist-test")
    act(b["id"], "cancel", PATIENT)
    resp = client.get(BASE, params={"specialty": "cardiologist-test"})
    assert resp.json()["total"] == 2
    resp = client.get(BASE, params=[("specialty", "cardiologist-test"), ("status", "new"), ("status", "cancelled")])
    assert resp.json()["total"] == 2
    resp = client.get(BASE, params={"specialty": "cardiologist-test", "status": "cancelled"})
    assert [x["id"] for x in resp.json()["items"]] == [b["id"]]
    resp = client.get(BASE, params={"specialty": "cardiologist-test", "limit": 1})
    assert len(resp.json()["items"]) == 1 and resp.json()["items"][0]["id"] == b["id"]
    assert a["id"] != b["id"]
    assert client.get(BASE, params={"limit": 101}).status_code == 422


@pytest.mark.parametrize("state_action", [("new", "cancel"), ("on_review", "cancel")])
def test_cancel_from_several_states(state_action):
    state, action = state_action
    appt = create()
    if state == "on_review":
        act(appt["id"], "start_review", REGISTRY)
    resp = act(appt["id"], action, PATIENT, comment="передумал")
    assert resp.json()["status"] == "cancelled"
