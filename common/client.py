import json
import urllib.error
import urllib.request


class ServiceError(Exception):
    def __init__(self, service, status, detail):
        super().__init__(detail)
        self.service = service
        self.status = status
        self.detail = detail


# главная функция для похода в другой сервис
# method это get или post, body уйдёт в виде json
def call(service, method, url, body=None, timeout=3):
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    try:
        # открываем запрос с таймаутом, чтобы не висеть вечно
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            return json.loads(raw.decode("utf-8")) if raw else {}
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8", "replace")
        detail = raw
        try:
            detail = json.loads(raw).get("detail", raw)
        except ValueError:
            pass
        raise ServiceError(service, 502, detail)
    except OSError:
        raise ServiceError(service, 503, "сервис " + service + " недоступен")
