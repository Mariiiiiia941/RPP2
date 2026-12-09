"""Сервис без хранения состояния в процессе.

Счётчик посещений хранится в PostgreSQL (таблица counters).
Периодическая задача выполняется одним экземпляром за интервал:
распределённая блокировка pg_try_advisory_xact_lock + таблица job_runs.
"""
import logging
import os
import threading
import time

import psycopg2
from psycopg2 import pool
from flask import Flask, jsonify

INSTANCE_ID = os.environ.get("INSTANCE_ID", "instance-1")
PORT = int(os.environ.get("PORT", "5001"))
DATABASE_URL = os.environ.get(
    "DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/lab7"
)
JOB_INTERVAL = 10          # секунд
JOB_LOCK_KEY = 7001        # ключ блокировки задачи (одинаков для всех экземпляров)
INIT_LOCK_KEY = 7000       # ключ блокировки на время создания таблиц

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s.%(msecs)03d [%(name)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(INSTANCE_ID)
logging.getLogger("werkzeug").setLevel(logging.WARNING)

app = Flask(__name__)
db_pool = None


def connect_pool():
    """Создаёт пул соединений; ждёт готовности БД."""
    global db_pool
    while True:
        try:
            db_pool = pool.ThreadedConnectionPool(1, 10, DATABASE_URL)
            return
        except psycopg2.OperationalError as exc:
            log.info("БД недоступна, повтор через 1 с: %s", str(exc).strip())
            time.sleep(1)


def init_db():
    """Создаёт таблицы. Блокировка исключает гонку при одновременном старте."""
    conn = db_pool.getconn()
    try:
        with conn, conn.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(%s)", (INIT_LOCK_KEY,))
            cur.execute(
                """CREATE TABLE IF NOT EXISTS counters (
                       name  text PRIMARY KEY,
                       value bigint NOT NULL DEFAULT 0)"""
            )
            cur.execute(
                "INSERT INTO counters (name, value) VALUES ('visits', 0) "
                "ON CONFLICT (name) DO NOTHING"
            )
            cur.execute(
                """CREATE TABLE IF NOT EXISTS job_runs (
                       slot        bigint PRIMARY KEY,
                       instance_id text   NOT NULL,
                       started_at  timestamptz NOT NULL DEFAULT now())"""
            )
    finally:
        db_pool.putconn(conn)


# ---------------------------------------------------------------- эндпоинты
@app.get("/health")
def health():
    return jsonify(status="ok", instance=INSTANCE_ID)


@app.get("/process")
def process():
    return jsonify(instance=INSTANCE_ID)


@app.post("/visits")
def add_visit():
    conn = db_pool.getconn()
    try:
        with conn, conn.cursor() as cur:
            cur.execute(
                "UPDATE counters SET value = value + 1 "
                "WHERE name = 'visits' RETURNING value"
            )
            value = cur.fetchone()[0]
    finally:
        db_pool.putconn(conn)
    return jsonify(visits=value, instance=INSTANCE_ID)


@app.get("/visits")
def get_visits():
    conn = db_pool.getconn()
    try:
        with conn, conn.cursor() as cur:
            cur.execute("SELECT value FROM counters WHERE name = 'visits'")
            value = cur.fetchone()[0]
    finally:
        db_pool.putconn(conn)
    return jsonify(visits=value, instance=INSTANCE_ID)


# ------------------------------------------------- периодическая задача
def run_job_once():
    conn = db_pool.getconn()
    try:
        with conn, conn.cursor() as cur:      # одна транзакция
            cur.execute("SELECT pg_try_advisory_xact_lock(%s)", (JOB_LOCK_KEY,))
            if not cur.fetchone()[0]:
                log.info("блокировка занята другим экземпляром — запуск пропущен")
                return
            slot = int(time.time()) // JOB_INTERVAL * JOB_INTERVAL
            cur.execute("SELECT 1 FROM job_runs WHERE slot = %s", (slot,))
            if cur.fetchone():
                log.info("задача для интервала %s уже выполнена — пропуск", slot)
                return
            log.info("ВЫПОЛНЯЮ задачу, интервал %s", slot)
            time.sleep(0.3)                   # имитация полезной работы
            cur.execute(
                "INSERT INTO job_runs (slot, instance_id) VALUES (%s, %s)",
                (slot, INSTANCE_ID),
            )
        # COMMIT -> блокировка транзакционного уровня снимается автоматически
    finally:
        db_pool.putconn(conn)


def job_loop():
    while True:
        time.sleep(JOB_INTERVAL)
        try:
            run_job_once()
        except Exception as exc:              # задача не должна падать насовсем
            log.error("ошибка задачи: %s", exc)


def main():
    connect_pool()
    init_db()
    threading.Thread(target=job_loop, daemon=True).start()
    log.info("экземпляр %s запущен на порту %s", INSTANCE_ID, PORT)
    app.run(host="0.0.0.0", port=PORT, debug=False, threaded=True)


if __name__ == "__main__":
    main()
