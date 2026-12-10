import ast
import io
import os
import zipfile

# лимит размера после распаковки, это защита от архива-бомбы
MAX_UNPACKED = 50 * 1024 * 1024
ENTRY_NAMES = ("main.py", "__main__.py")


# одна проверка это словарь, critical значит, что провал роняет всю сборку
def _check(name, ok, detail, critical=True):
    return {"name": name, "ok": ok, "detail": detail, "critical": critical}


def _syntax_errors(files):
    errors = []
    for name, text in files:
        try:
            ast.parse(text, filename=name)
        except SyntaxError as err:
            errors.append(name + ", строка " + str(err.lineno) + ": " + str(err.msg))
    return errors


def _is_entry(name, text):
    return os.path.basename(name) in ENTRY_NAMES or "if __name__ ==" in text


def _run_zip(raw):
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile:
        return [_check("архив читается", False, "файл не похож на zip")]
    infos = [i for i in zf.infolist() if not i.is_dir()]
    checks = [_check("архив читается", True, str(len(infos)) + " файлов")]
    unpacked = sum(i.file_size for i in infos)
    if unpacked > MAX_UNPACKED:
        checks.append(_check("размер распакованного архива", False, "больше 50 МБ"))
        return checks
    texts = []
    for info in infos:
        if info.filename.endswith(".py"):
            texts.append((info.filename, zf.read(info).decode("utf-8", "replace")))
    checks.append(_check("есть исходники python", bool(texts), "файлов .py: " + str(len(texts))))
    entries = [name for name, text in texts if _is_entry(name, text)]
    checks.append(_check("есть точка входа", bool(entries), "найдено: " + (", ".join(entries) or "нет")))
    errors = _syntax_errors(texts)
    detail = "ошибок: " + str(len(errors))
    if errors:
        detail += ", первая: " + errors[0]
    checks.append(_check("синтаксис python", not errors, detail))
    names = [os.path.basename(i.filename).lower() for i in infos]
    checks.append(_check("есть README", "readme.md" in names, "желательно добавить README", critical=False))
    return checks


def _run_single(filename, raw):
    if not filename.lower().endswith(".py"):
        return [_check("формат файла", False, "принимаем zip или .py")]
    text = raw.decode("utf-8", "replace")
    errors = _syntax_errors([(filename, text)])
    detail = "ошибок: " + str(len(errors))
    if errors:
        detail += ", " + errors[0]
    return [
        _check("формат файла", True, ".py"),
        _check("синтаксис python", not errors, detail),
    ]


def run(filename, raw):
    if len(raw) == 0:
        checks = [_check("файл не пустой", False, "0 байт")]
    elif raw[:2] == b"PK":
        checks = _run_zip(raw)
    else:
        checks = _run_single(filename, raw)
    passed = all(c["ok"] for c in checks if c["critical"])
    return {"passed": passed, "checks": checks}
