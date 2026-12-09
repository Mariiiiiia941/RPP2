"""Балансировщик нагрузки: Round Robin + фоновая проверка /health."""
import logging
import os
import threading
import time

import requests
from flask import Flask, Response, jsonify, request

PORT = int(os.environ.get("PORT", "8000"))
HEALTH_INTERVAL = 5     # секунд между проверками
HEALTH_TIMEOUT = 1      # секунд на ответ /health
PROXY_TIMEOUT = 10

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s.%(msecs)03d [balancer] %(message)s",
    datefmt="%H:%M:%S",
)
logging.getLogger("werkzeug").setLevel(logging.WARNING)
log = logging.getLogger("balancer")

app = Flask(__name__)
app.json.ensure_ascii = False   # русский текст в JSON без экранирования

# Пул экземпляров: [{"host": ..., "port": ..., "healthy": bool}]
pool = []
pool_lock = threading.Lock()
rr_counter = 0          # n — порядковый номер запроса (с нуля)

HOP_BY_HOP = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailers", "transfer-encoding", "upgrade", "content-length",
    "content-encoding", "host",
}


def check(host, port):
    """True, если GET /health вернул 200 за HEALTH_TIMEOUT секунд."""
    try:
        r = requests.get(f"http://{host}:{port}/health", timeout=HEALTH_TIMEOUT)
        return r.status_code == 200
    except requests.RequestException:
        return False


def health_loop():
    while True:
        with pool_lock:
            snapshot = [(i["host"], i["port"]) for i in pool]
        for host, port in snapshot:
            ok = check(host, port)
            with pool_lock:
                for inst in pool:
                    if inst["host"] == host and inst["port"] == port:
                        if inst["healthy"] != ok:
                            log.info("%s:%s -> %s", host, port,
                                     "ДОСТУПЕН (возврат в пул)" if ok
                                     else "НЕДОСТУПЕН (исключён из пула)")
                        inst["healthy"] = ok
        time.sleep(HEALTH_INTERVAL)


def find(host, port):
    for inst in pool:
        if inst["host"] == host and inst["port"] == port:
            return inst
    return None


# ------------------------------------------------ управление пулом
@app.get("/instances")
def list_instances():
    with pool_lock:
        return jsonify([
            {"host": i["host"], "port": i["port"],
             "status": "доступен" if i["healthy"] else "недоступен"}
            for i in pool
        ])


@app.post("/instances")
def add_instance():
    data = request.get_json(silent=True) or request.form
    try:
        host, port = str(data["host"]), int(data["port"])
    except (KeyError, ValueError, TypeError):
        return jsonify(error="нужны параметры host и port"), 400
    with pool_lock:
        if find(host, port):
            return jsonify(error="экземпляр уже в пуле"), 409
    healthy = check(host, port)
    with pool_lock:
        pool.append({"host": host, "port": port, "healthy": healthy})
    log.info("добавлен %s:%s (%s)", host, port, "доступен" if healthy else "недоступен")
    return jsonify(host=host, port=port, healthy=healthy), 201


@app.delete("/instances/<hostport>")
def delete_instance(hostport):
    try:
        host, port = hostport.rsplit(":", 1)
        port = int(port)
    except ValueError:
        return jsonify(error="формат: <host>:<port>"), 400
    with pool_lock:
        inst = find(host, port)
        if not inst:
            return jsonify(error="экземпляр не найден"), 404
        pool.remove(inst)
    log.info("удалён %s:%s", host, port)
    return jsonify(deleted=hostport)


# ------------------------------------------------ Round Robin и проксирование
def pick_instance():
    """i = n mod k, где k — число экземпляров в активном пуле."""
    global rr_counter
    with pool_lock:
        active = [i for i in pool if i["healthy"]]
        if not active:
            return None
        inst = active[rr_counter % len(active)]
        rr_counter += 1
        return inst["host"], inst["port"]


@app.route("/", defaults={"path": ""},
           methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"])
@app.route("/<path:path>",
           methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"])
def proxy(path):
    target = pick_instance()
    if target is None:
        return jsonify(error="нет доступных экземпляров"), 503
    host, port = target
    url = f"http://{host}:{port}/{path}"
    headers = {k: v for k, v in request.headers if k.lower() not in HOP_BY_HOP}
    try:
        r = requests.request(request.method, url, params=request.args,
                             data=request.get_data(), headers=headers,
                             timeout=PROXY_TIMEOUT)
    except requests.RequestException as exc:
        log.info("ошибка при обращении к %s:%s: %s", host, port, type(exc).__name__)
        return jsonify(error=f"экземпляр {host}:{port} не ответил"), 502
    out = [(k, v) for k, v in r.headers.items() if k.lower() not in HOP_BY_HOP]
    resp = Response(r.content, r.status_code, out)
    resp.headers["X-Upstream"] = f"{host}:{port}"
    return resp


def init_pool():
    spec = os.environ.get("INSTANCES", "localhost:5001,localhost:5002,localhost:5003")
    for item in filter(None, (s.strip() for s in spec.split(","))):
        host, port = item.rsplit(":", 1)
        pool.append({"host": host, "port": int(port), "healthy": check(host, int(port))})


if __name__ == "__main__":
    init_pool()
    threading.Thread(target=health_loop, daemon=True).start()
    # debug=False: иначе перезагрузчик запустит приложение (и поток проверки) дважды
    app.run(host="0.0.0.0", port=PORT, debug=False, threaded=True)
