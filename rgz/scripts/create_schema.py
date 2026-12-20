"""Создание схемы БД. Запуск: python -m scripts.create_schema (сервис migrate)."""

import time

from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.db import get_engine, metadata

# История только добавляется: UPDATE и DELETE запрещены триггером.
HISTORY_GUARD = """
CREATE OR REPLACE FUNCTION forbid_history_change() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'appointment_history is append-only';
END;
$$ LANGUAGE plpgsql
"""


def main() -> None:
    engine = get_engine()
    for attempt in range(10):
        try:
            metadata.create_all(engine)
            break
        except OperationalError:
            if attempt == 9:
                raise
            time.sleep(2)
    with engine.begin() as conn:
        conn.execute(text(HISTORY_GUARD))
        conn.execute(text("DROP TRIGGER IF EXISTS trg_history_append_only ON appointment_history"))
        conn.execute(
            text(
                "CREATE TRIGGER trg_history_append_only BEFORE UPDATE OR DELETE "
                "ON appointment_history FOR EACH ROW EXECUTE FUNCTION forbid_history_change()"
            )
        )
    print("Schema is ready")


if __name__ == "__main__":
    main()
