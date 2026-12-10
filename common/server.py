import json
import re
import sys
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from common.client import ServiceError


# помощник, который собирает адрес, метод и функцию в одну строку списка
def route(method, pattern, fn):
    return (method, re.compile(pattern), fn)


# создаём обработчик под список маршрутов, так он знает все адреса
def make_handler(routes):
    class Handler(BaseHTTPRequestHandler):
        def _dispatch(self, method):
            url = urlparse(self.path)
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b""
            body = None
            if raw:
                try:
                    body = json.loads(raw.decode("utf-8"))
                except ValueError:
                    return self._send(400, {"detail": "тело запроса должно быть json"})
            for route_method, pattern, fn in routes:
                if route_method != method:
                    continue
                found = pattern.fullmatch(url.path)
                if not found:
                    continue
                try:
                    status, payload = fn(body=body, query=parse_qs(url.query), **found.groupdict())
                except ServiceError as err:
                    kind = "unavailable" if err.status == 503 else "error"
                    return self._send(err.status, {"error": err.service + "_" + kind, "detail": err.detail})
                except Exception:
                    traceback.print_exc(file=sys.stderr)
                    return self._send(500, {"detail": "внутренняя ошибка сервиса"})
                return self._send(status, payload)
            return self._send(404, {"detail": "нет такого адреса"})

        def _send(self, status, payload):
            if isinstance(payload, bytes):
                data = payload
                ctype = "text/html; charset=utf-8"
            else:
                data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                ctype = "application/json; charset=utf-8"
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            self._dispatch("GET")

        def do_POST(self):
            self._dispatch("POST")

        def log_message(self, fmt, *args):
            return

    return Handler


def serve(routes, port, host="0.0.0.0"):
    server = ThreadingHTTPServer((host, port), make_handler(routes))
    server.serve_forever()


def start_background(routes, port=0, host="127.0.0.1"):
    server = ThreadingHTTPServer((host, port), make_handler(routes))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server
