# Запись к врачу (вариант 16)

![pipeline](https://github.com/<ВАШ_ЛОГИН>/<ИМЯ_РЕПОЗИТОРИЯ>/actions/workflows/pipeline.yml/badge.svg)

Учебное приложение: обработка сущности **«Запись на приём»**. Роли: пациент (`patient`), регистратура (`registry`), врач (`doctor`), Система (`system`).
Стек: Python 3.12, FastAPI, SQLAlchemy 2.x, PostgreSQL 16, Docker, Docker Compose, GitHub Actions.

## Запуск в Docker

```bash
cp .env.example .env          # задать POSTGRES_PASSWORD в .env
docker compose --env-file .env up -d --build
curl http://localhost:8000/health
```

Compose поднимает `db` (готовый образ `postgres:16-alpine`, порт наружу не публикуется), `migrate` (создаёт схему и завершается) и `app` (порт 8000). Документация API: http://localhost:8000/docs

Остановка: `docker compose down` (данные сохраняются в томе `pgdata`; `docker compose down -v` удалит и том).

## Запуск тестов локально

```bash
pip install -r requirements-dev.txt
docker run -d --name pg -e POSTGRES_PASSWORD=devpass -e POSTGRES_DB=appointments -p 5432:5432 postgres:16-alpine
export POSTGRES_PASSWORD=devpass POSTGRES_HOST=localhost
python -m scripts.create_schema
pytest -q
ruff check .
```

## Пример работы с API

Заголовки: `X-Role` (`patient`, `registry`, `doctor`, `system`) и `X-Actor` (имя исполнителя латиницей).

```bash
H='-H Content-Type:application/json -H X-Actor:ivanov'
ID=$(curl -s -X POST localhost:8000/api/v1/appointments $H -H X-Role:patient \
  -d '{"patient_name":"Иванов Иван","patient_phone":"+79130000000","specialty":"therapist","reason":"Боль в горле","preferred_date":"2030-01-10"}' | jq -r .id)
curl -s -X POST localhost:8000/api/v1/appointments/$ID/actions/start_review $H -H X-Role:registry -d '{}'
curl -s localhost:8000/api/v1/appointments/$ID/actions -H X-Role:registry
curl -s localhost:8000/api/v1/appointments/$ID/history
```

Действия: `start_review`, `request_info`, `resubmit`, `reject`, `schedule`, `prepare_card`, `confirm_visit`, `complete_visit`, `mark_no_show`, `expire`, `cancel`.
Коды ошибок: 404 — не найдено, 403 — роль не имеет права, 409 — действие недопустимо в состоянии, 422 — не выполнено условие или неверные данные. Формат: `{"error": "...", "detail": "..."}`.

## Структура

| Путь | Содержимое |
|---|---|
| `docs/` | BPMN (`bpmn_to_be.bpmn`, `.png`), диаграмма состояний (`state_diagram.dot`, `.png`), `transitions.md`, `pipeline_sequential_no_cache.yml` (вариант «до» для замера CI) |
| `app/` | FastAPI: `fsm.py` — автомат (таблица переходов, без классов), `db.py` — таблицы, `main.py` — API |
| `scripts/` | `create_schema.py` — создание схемы БД |
| `tests/` | pytest |
| `.github/workflows/pipeline.yml` | lint, test, build (параллельно) → deploy после слияния в main |

## Секреты и защита ветки

Секрет `POSTGRES_PASSWORD`: Settings → Secrets and variables → Actions. Защита `main`: обязательные проверки `lint`, `test`, `build`, только через pull request, без обхода для администраторов.

