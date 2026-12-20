#!/usr/bin/env python3
"""Loopback-only static server for the HAProxy service portal assets.

HAProxy's http-request return file is limited to its internal buffer (16 KB),
which is smaller than the vendored Wujie bundle, so the portal assets are
served by this small helper on 127.0.0.1 and exposed through HAProxy.
"""

import mimetypes
import socketserver
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path("/etc/ambari-haproxy/portal")
MANIFEST = Path("/etc/ambari-haproxy/portal.json")
FILES = {
    "/": "index.html",
    "/index.html": "index.html",
    "/portal.js": "portal.js",
    "/portal.css": "portal.css",
    "/vendor/wujie.iife.js": "vendor/wujie.iife.js",
    "/vendor/LICENSE.wujie.txt": "vendor/LICENSE.wujie.txt",
    "/__wujie_empty.html": "empty.html",
}
TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
}


class Handler(BaseHTTPRequestHandler):
    server_version = "AmbariPortal/1.0"

    def _serve(self, head_only):
        path = self.path.split("?", 1)[0]
        if path == "/favicon.ico":
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if path == "/__ambari/portal.json":
            target = MANIFEST
        elif path in FILES:
            target = ROOT / FILES[path]
        else:
            self.send_error(404)
            return
        try:
            data = target.read_bytes()
        except OSError:
            self.send_error(404)
            return
        content_type = TYPES.get(target.suffix, mimetypes.guess_type(str(target))[0] or "application/octet-stream")
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if not head_only:
            self.wfile.write(data)

    def do_GET(self):
        self._serve(False)

    def do_HEAD(self):
        self._serve(True)

    def log_message(self, fmt, *args):
        sys.stderr.write("portal: " + (fmt % args) + "\n")


class Server(socketserver.ThreadingMixIn, HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def main():
    host = sys.argv[1] if len(sys.argv) > 1 else "127.0.0.1"
    port = int(sys.argv[2]) if len(sys.argv) > 2 else 18090
    Server((host, port), Handler).serve_forever()


if __name__ == "__main__":
    main()
