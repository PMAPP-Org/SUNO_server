"""S3 mínimo que imita a Cloudflare R2 en lo que rompió el primer backup real.

R2 devuelve `x-amz-version-id` al subir un objeto, pero responde 501 a toda
petición con `versionId`. rclone 1.60.1 (el de Debian) usa ese id en el HEAD con
que comprueba cada subida, así que el objeto quedaba en el bucket y la subida
fallaba. El simulacro de backup.yml usa un directorio local y no lo detecta.
"""

import hashlib
from email.utils import formatdate
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

OBJECTS: dict[str, tuple[bytes, str]] = {}


class FakeR2(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _reply(self, status: int, size: int = 0, **headers: str) -> None:
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name.replace("_", "-"), value)
        self.send_header("Content-Length", str(size))
        self.end_headers()

    def do_PUT(self) -> None:
        body = self.rfile.read(int(self.headers["Content-Length"]))
        OBJECTS[urlsplit(self.path).path] = (body, self.headers.get("x-amz-meta-mtime", ""))
        self._reply(200, ETag=f'"{hashlib.md5(body).hexdigest()}"', x_amz_version_id="v1")  # noqa: S324

    def do_HEAD(self) -> None:
        url = urlsplit(self.path)
        if "versionId" in parse_qs(url.query):
            self._reply(501)
        elif url.path not in OBJECTS:
            self._reply(404)
        else:
            body, mtime = OBJECTS[url.path]
            self._reply(
                200,
                len(body),
                ETag=f'"{hashlib.md5(body).hexdigest()}"',  # noqa: S324
                Last_Modified=formatdate(usegmt=True),
                x_amz_meta_mtime=mtime,
            )


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 9000), FakeR2).serve_forever()  # noqa: S104
