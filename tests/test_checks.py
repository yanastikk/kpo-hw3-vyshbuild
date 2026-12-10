import io
import unittest
import zipfile

from analyze import checks


# собираем архив прямо в памяти, на диск ничего не пишем
def make_zip(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, text in files.items():
            zf.writestr(name, text)
    return buf.getvalue()


def failed_names(result):
    return [c["name"] for c in result["checks"] if c["critical"] and not c["ok"]]


class ChecksTest(unittest.TestCase):
    def test_good_project_passes(self):
        raw = make_zip({"main.py": "print(1)\n", "README.md": "hi"})
        result = checks.run("hw.zip", raw)
        self.assertTrue(result["passed"])

    # только README, исходников нет, сборка должна упасть
    def test_readme_only_fails(self):
        raw = make_zip({"README.md": "только readme"})
        result = checks.run("hw.zip", raw)
        self.assertFalse(result["passed"])
        self.assertIn("есть исходники python", failed_names(result))

    def test_syntax_error_fails(self):
        raw = make_zip({"main.py": "def broken(:\n"})
        result = checks.run("hw.zip", raw)
        self.assertFalse(result["passed"])
        self.assertIn("синтаксис python", failed_names(result))

    def test_missing_readme_is_only_warning(self):
        raw = make_zip({"app.py": "x = 1\n", "__main__.py": "print(x)\n"})
        result = checks.run("hw.zip", raw)
        self.assertTrue(result["passed"])
        readme = [c for c in result["checks"] if c["name"] == "есть README"][0]
        self.assertFalse(readme["ok"])

    def test_empty_file_fails(self):
        result = checks.run("hw.zip", b"")
        self.assertFalse(result["passed"])

    def test_broken_zip_fails(self):
        result = checks.run("hw.zip", b"PK broken bytes")
        self.assertFalse(result["passed"])
        self.assertIn("архив читается", failed_names(result))

    def test_single_py_file(self):
        self.assertTrue(checks.run("main.py", b"x = 1\n")["passed"])
        self.assertFalse(checks.run("main.py", b"def f(:\n")["passed"])

    def test_other_extension_rejected(self):
        self.assertFalse(checks.run("notes.txt", b"hello")["passed"])


if __name__ == "__main__":
    unittest.main()
