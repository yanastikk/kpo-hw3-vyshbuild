import base64
import io
import json
import socket
import tempfile
import unittest
import urllib.error
import urllib.request
import zipfile

from analyze.app import make_routes as analyze_routes
from common.server import start_background
from gateway.app import make_routes as gateway_routes
from store.app import make_routes as store_routes


# берём свободный порт, чтобы тесты не мешали друг другу
def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def good_zip():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("main.py", "print('ok')\n")
        zf.writestr("README.md", "readme")
    return base64.b64encode(buf.getvalue()).decode("ascii")


# простой запрос к серверу, без лишних библиотек
def request(method, url, body=None):
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read() or b"{}")


class PipelineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.store = start_background(store_routes({"data_dir": self.tmp + "/store"}))
        self.store_url = "http://127.0.0.1:" + str(self.store.server_address[1])
        self.analyze_port = free_port()
        self.analyze = self._start_analyze()
        self.analyze_url = "http://127.0.0.1:" + str(self.analyze_port)
        self.gateway = start_background(gateway_routes({
            "data_dir": self.tmp + "/gateway",
            "store_url": self.store_url,
            "analyze_url": self.analyze_url,
        }))
        self.gw = "http://127.0.0.1:" + str(self.gateway.server_address[1])

    def tearDown(self):
        for server in (self.gateway, self.analyze, self.store):
            try:
                server.shutdown()
                server.server_close()
            except Exception:
                pass

    def _start_analyze(self):
        return start_background(analyze_routes({
            "data_dir": self.tmp + "/analyze",
            "store_url": self.store_url,
        }), port=self.analyze_port)

    def submit(self, student, content):
        return request("POST", self.gw + "/assignments/1/submissions", {
            "student": student,
            "filename": "hw.zip",
            "content_base64": content,
        })

    def test_good_submission_is_checked(self):
        status, body = self.submit("Соколова", good_zip())
        self.assertEqual(status, 201)
        self.assertTrue(body["report"]["passed"])
        self.assertEqual(body["submission"]["status"], "checked")

    def test_empty_submission_gets_failed_report(self):
        status, body = self.submit("Иванов", "")
        self.assertEqual(status, 201)
        self.assertFalse(body["report"]["passed"])

    def test_bad_base64_is_rejected(self):
        status, _ = self.submit("Иванов", "%%% не base64")
        self.assertEqual(status, 400)

    def test_store_down_gives_clear_error(self):
        self.store.shutdown()
        self.store.server_close()
        status, body = self.submit("Иванов", good_zip())
        self.assertEqual(status, 503)
        self.assertEqual(body["error"], "store_unavailable")

    def test_analyze_down_then_retry(self):
        self.analyze.shutdown()
        self.analyze.server_close()
        status, body = self.submit("Петрова", good_zip())
        self.assertEqual(status, 503)
        self.assertEqual(body["error"], "analyze_unavailable")
        sid = body["submission_id"]

        self.analyze = self._start_analyze()
        status, body = request("POST", self.gw + "/submissions/" + sid + "/analyze")
        self.assertEqual(status, 201)
        self.assertTrue(body["report"]["passed"])

    def test_assignment_summary_totals(self):
        self.submit("Соколова", good_zip())
        self.submit("Иванов", "")
        status, body = request("GET", self.gw + "/assignments/1/reports")
        self.assertEqual(status, 200)
        self.assertEqual(body["totals"]["total"], 2)
        self.assertEqual(body["totals"]["passed"], 1)
        self.assertEqual(body["totals"]["failed"], 1)

    def test_unknown_route(self):
        status, _ = request("GET", self.gw + "/nothing")
        self.assertEqual(status, 404)


if __name__ == "__main__":
    unittest.main()
