import base64
import binascii
import json
import os
import re
import uuid

from common.server import route, serve

# id файла это 32 символа в hex, так мы не даём подставить чужой путь
ID_PATTERN = re.compile(r"[0-9a-f]{32}")


# хранилище файлов, одна папка, рядом с каждым файлом лежит json с его именем
def make_routes(cfg):
    data_dir = cfg["data_dir"]
    os.makedirs(data_dir, exist_ok=True)

    def health(body, query):
        return 200, {"service": "store", "status": "ok"}

    def save(body, query):
        body = body or {}
        if "content_base64" not in body:
            return 400, {"detail": "нет поля content_base64"}
        try:
            raw = base64.b64decode(body["content_base64"], validate=True)
        except (binascii.Error, ValueError):
            return 400, {"detail": "файл должен быть в base64"}
        filename = body.get("filename") or "file"
        file_id = uuid.uuid4().hex
        with open(os.path.join(data_dir, file_id), "wb") as f:
            f.write(raw)
        with open(os.path.join(data_dir, file_id + ".json"), "w", encoding="utf-8") as f:
            json.dump({"filename": filename, "size": len(raw)}, f, ensure_ascii=False)
        return 201, {"file_id": file_id, "filename": filename, "size": len(raw)}

    def get(body, query, file_id):
        path = os.path.join(data_dir, file_id)
        if not ID_PATTERN.fullmatch(file_id) or not os.path.exists(path):
            return 404, {"detail": "файл не найден"}
        with open(path, "rb") as f:
            raw = f.read()
        with open(path + ".json", encoding="utf-8") as f:
            meta = json.load(f)
        return 200, {
            "file_id": file_id,
            "filename": meta["filename"],
            "content_base64": base64.b64encode(raw).decode("ascii"),
        }

    return [
        route("GET", r"/health", health),
        route("POST", r"/files", save),
        route("GET", r"/files/(?P<file_id>[^/]+)", get),
    ]


def main():
    cfg = {"data_dir": os.environ.get("DATA_DIR", "/data")}
    serve(make_routes(cfg), int(os.environ.get("PORT", "8000")))


if __name__ == "__main__":
    main()
