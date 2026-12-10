import base64
import json
import os
import re
from datetime import datetime, timezone

from analyze import checks
from common.client import ServiceError, call
from common.server import route, serve

# id сдачи проверяем, потому что он попадает в имя файла
ID_PATTERN = re.compile(r"[0-9a-f]{32}")


# отчёты лежат в папке, по одному файлу на сдачу
def make_routes(cfg):
    data_dir = cfg["data_dir"]
    store_url = cfg["store_url"]
    os.makedirs(data_dir, exist_ok=True)

    def report_path(submission_id):
        if not ID_PATTERN.fullmatch(submission_id):
            return None
        return os.path.join(data_dir, submission_id + ".json")

    def health(body, query):
        return 200, {"service": "analyze", "status": "ok"}

    def analyze(body, query):
        body = body or {}
        for key in ("submission_id", "assignment_id", "file_id"):
            if not body.get(key):
                return 400, {"detail": "нет поля " + key}
        if not ID_PATTERN.fullmatch(body["submission_id"]):
            return 400, {"detail": "некорректный submission_id"}
        try:
            stored = call("store", "GET", store_url + "/files/" + body["file_id"])
        except ServiceError as err:
            return 502, {"error": "store_unavailable", "detail": "не удалось получить файл из store: " + err.detail}
        raw = base64.b64decode(stored["content_base64"])
        result = checks.run(stored.get("filename", ""), raw)
        report = {
            "submission_id": body["submission_id"],
            "assignment_id": body["assignment_id"],
            "status": "passed" if result["passed"] else "failed",
            "passed": result["passed"],
            "checks": result["checks"],
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        with open(report_path(body["submission_id"]), "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False)
        return 201, report

    def list_reports(body, query):
        assignment = query.get("assignment_id", [None])[0]
        items = []
        for name in sorted(os.listdir(data_dir)):
            if not name.endswith(".json"):
                continue
            with open(os.path.join(data_dir, name), encoding="utf-8") as f:
                rep = json.load(f)
            if assignment is None or rep["assignment_id"] == assignment:
                items.append(rep)
        return 200, {"reports": items}

    def get_report(body, query, submission_id):
        path = report_path(submission_id)
        if path is None or not os.path.exists(path):
            return 404, {"detail": "отчёта нет"}
        with open(path, encoding="utf-8") as f:
            return 200, json.load(f)

    return [
        route("GET", r"/health", health),
        route("POST", r"/analyze", analyze),
        route("GET", r"/reports", list_reports),
        route("GET", r"/reports/(?P<submission_id>[^/]+)", get_report),
    ]


def main():
    cfg = {
        "data_dir": os.environ.get("DATA_DIR", "/data"),
        "store_url": os.environ.get("STORE_URL", "http://store:8000"),
    }
    serve(make_routes(cfg), int(os.environ.get("PORT", "8000")))


if __name__ == "__main__":
    main()
