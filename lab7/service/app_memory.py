"""Раздел II: сервис со счётчиком в памяти процесса (состояние хранится в процессе)."""
import os
import threading

from flask import Flask, jsonify

INSTANCE_ID = os.environ.get("INSTANCE_ID", "instance-1")
PORT = int(os.environ.get("PORT", "5001"))

app = Flask(__name__)

visits = 0                     # счётчик посещений в памяти процесса
visits_lock = threading.Lock()


@app.get("/health")
def health():
    return jsonify(status="ok", instance=INSTANCE_ID)


@app.get("/process")
def process():
    return jsonify(instance=INSTANCE_ID)


@app.post("/visits")
def add_visit():
    global visits
    with visits_lock:
        visits += 1
        value = visits
    return jsonify(visits=value, instance=INSTANCE_ID)


@app.get("/visits")
def get_visits():
    return jsonify(visits=visits, instance=INSTANCE_ID)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=PORT, debug=False, threaded=True)
