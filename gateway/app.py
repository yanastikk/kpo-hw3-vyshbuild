import base64
import binascii
import json
import os
import threading
import uuid
from datetime import datetime, timezone
from urllib.parse import quote

from common.client import ServiceError, call
from common.server import route, serve

# путь к странице сводки, она лежит рядом с этим файлом
VIEW_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "view.html")


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Registry:
    def __init__(self, path):
        self._path = path
        # замок нужен, потому что запросы идут параллельно
        self._lock = threading.Lock()
        self._items = {}
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                self._items = json.load(f)

    def add(self, item):
        with self._lock:
            self._items[item["id"]] = item
            self._save()
            return dict(item)

    def update(self, sid, **fields):
        with self._lock:
            self._items[sid].update(fields)
            self._save()
            return dict(self._items[sid])

    def get(self, sid):
        item = self._items.get(sid)
        return dict(item) if item else None

    def for_assignment(self, assignment_id):
        return [dict(s) for s in self._items.values() if s["assignment_id"] == assignment_id]

    def _save(self):
        tmp = self._path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self._items, f, ensure_ascii=False)
        os.replace(tmp, self._path)


def make_routes(cfg):
    os.makedirs(cfg["data_dir"], exist_ok=True)
    registry = Registry(os.path.join(cfg["data_dir"], "submissions.json"))
    store_url = cfg["store_url"]
    analyze_url = cfg["analyze_url"]

    def run_analysis(sid):
        sub = registry.get(sid)
        try:
            report = call("analyze", "POST", analyze_url + "/analyze", {
                "submission_id": sid,
                "assignment_id": sub["assignment_id"],
                "file_id": sub["file_id"],
            })
        except ServiceError as err:
            return 503, {
                "error": "analyze_unavailable",
                "submission_id": sid,
                "status": "saved",
                "detail": err.detail + ". файл сохранён, проверка не выполнена, повторите запрос к /submissions/" + sid + "/analyze",
            }
        sub = registry.update(sid, status="checked", report_status=report["status"])
        return 201, {"submission": sub, "report": report}

    def health(body, query):
        return 200, {"service": "gateway", "status": "ok"}

    def submit(body, query, assignment_id):
        body = body or {}
        student = (body.get("student") or "").strip()
        filename = body.get("filename") or "file"
        if not student:
            return 400, {"detail": "укажите student"}
        if "content_base64" not in body:
            return 400, {"detail": "нет поля content_base64"}
        try:
            base64.b64decode(body["content_base64"], validate=True)
        except (binascii.Error, ValueError):
            return 400, {"detail": "файл должен быть в base64"}

        sub = registry.add({
            "id": uuid.uuid4().hex,
            "assignment_id": assignment_id,
            "student": student,
            "filename": filename,
            "status": "received",
            "file_id": None,
            "report_status": None,
            "created_at": _now(),
        })
        try:
            stored = call("store", "POST", store_url + "/files", {
                "filename": filename,
                "content_base64": body["content_base64"],
            })
        except ServiceError as err:
            registry.update(sub["id"], status="store_failed")
            return 503, {
                "error": "store_unavailable",
                "submission_id": sub["id"],
                "detail": err.detail + ". файл не сохранён, отправьте работу ещё раз",
            }
        registry.update(sub["id"], status="saved", file_id=stored["file_id"])
        return run_analysis(sub["id"])

    def retry(body, query, submission_id):
        sub = registry.get(submission_id)
        if sub is None:
            return 404, {"detail": "сдачи нет"}
        if sub["status"] == "store_failed":
            return 409, {"detail": "файла нет в store, отправьте работу заново"}
        return run_analysis(submission_id)

    def get_submission(body, query, submission_id):
        sub = registry.get(submission_id)
        if sub is None:
            return 404, {"detail": "сдачи нет"}
        return 200, sub

    def get_report(body, query, submission_id):
        try:
            return 200, call("analyze", "GET", analyze_url + "/reports/" + quote(submission_id))
        except ServiceError as err:
            return err.status, {"error": "analyze_unavailable", "detail": err.detail}

    def assignment_reports(body, query, assignment_id):
        subs = registry.for_assignment(assignment_id)
        unavailable = False
        by_sub = {}
        try:
            listed = call("analyze", "GET", analyze_url + "/reports?assignment_id=" + quote(assignment_id))
            by_sub = {r["submission_id"]: r for r in listed["reports"]}
        except ServiceError:
            unavailable = True
        rows = []
        for s in subs:
            rep = by_sub.get(s["id"])
            rows.append({
                "submission_id": s["id"],
                "student": s["student"],
                "filename": s["filename"],
                "submitted_at": s["created_at"],
                "status": s["status"],
                "build_passed": rep["passed"] if rep else None,
                "failed_checks": [c["name"] for c in rep["checks"] if c["critical"] and not c["ok"]] if rep else [],
            })
        totals = {
            "total": len(rows),
            "passed": sum(1 for r in rows if r["build_passed"] is True),
            "failed": sum(1 for r in rows if r["build_passed"] is False),
            "no_report": sum(1 for r in rows if r["build_passed"] is None),
        }
        return 200, {"assignment_id": assignment_id, "totals": totals, "rows": rows, "analyze_unavailable": unavailable}

    def view(body, query, assignment_id):
        with open(VIEW_PATH, "rb") as f:
            return 200, f.read()

    return [
        route("GET", r"/health", health),
        route("POST", r"/assignments/(?P<assignment_id>[^/]+)/submissions", submit),
        route("POST", r"/submissions/(?P<submission_id>[^/]+)/analyze", retry),
        route("GET", r"/submissions/(?P<submission_id>[^/]+)/report", get_report),
        route("GET", r"/submissions/(?P<submission_id>[^/]+)", get_submission),
        route("GET", r"/assignments/(?P<assignment_id>[^/]+)/reports", assignment_reports),
        route("GET", r"/view/(?P<assignment_id>[^/]+)", view),
    ]


def main():
    cfg = {
        "data_dir": os.environ.get("DATA_DIR", "/data"),
        "store_url": os.environ.get("STORE_URL", "http://store:8000"),
        "analyze_url": os.environ.get("ANALYZE_URL", "http://analyze:8000"),
    }
    serve(make_routes(cfg), int(os.environ.get("PORT", "8000")))


if __name__ == "__main__":
    main()
