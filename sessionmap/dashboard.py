"""Loopback dashboard and common local CLI options. Assets work on disk and inside a zipapp."""
from __future__ import annotations

import argparse
import errno
import gzip
import json
import os
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .metrics import periods

WEB = files("sessionmap").joinpath("web")
ASSETS = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
          "/map.svg": ("map.svg", "image/svg+xml"),
          "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
          "/sw.js": ("sw.js", "text/javascript"),
          **{"/" + p: (p, "image/png") for p in ("apple-touch-icon.png", "icon-192.png", "icon-512.png")},
          "/style.css": ("style.css", "text/css")}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, code, data, kind="application/json"):
        if not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()
        self.send_response(code)
        if len(data) >= 4096 and "gzip" in self.headers.get("Accept-Encoding", "").lower().split(", "):
            data = gzip.compress(data, compresslevel=3)
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache" if self.path == "/sw.js" else "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                         "manifest-src 'self'; worker-src 'self'; base-uri 'none'; object-src 'none'; frame-ancestors 'none'")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        port = self.server.server_port
        if self.path == "/healthz" and self.headers.get("Host") == f"127.0.0.1:{port}":
            return self.reply(200, {"ready": True})
        if self.headers.get("Host", "").lower() not in (f"127.0.0.1:{port}", f"localhost:{port}"):
            return self.reply(403, {})
        route = urlsplit(self.path)
        store = self.server.store
        try:
            if route.path in ASSETS:
                name, kind = ASSETS[route.path]
                return self.reply(200, WEB.joinpath(name).read_bytes(), kind)
            if route.path == "/api/sessions":
                info = store.overview()
                info["periods"] = periods(store.traces.values())
                return self.reply(200, info)
            if route.path == "/api/session":
                uid = parse_qs(route.query).get("id", [""])[0]
                data = store.traces.get(uid)
                if data:
                    return self.reply(200, data)
            return self.reply(404, {})
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass


def add_local_options(parser, default_port=None):
    parser.add_argument("--port", type=int, default=default_port, help="Cổng HTTP trên 127.0.0.1")
    parser.add_argument("--open", action=argparse.BooleanOptionalAction, default=True,
                        help="Tự mở trình duyệt khi chạy (mặc định bật)")
    parser.add_argument("--check", action="store_true", help="Kiểm tra nguồn và in thống kê rồi thoát")
    parser.add_argument("--codex-home", type=Path, default=os.getenv("CODEX_HOME") or Path.home() / ".codex")
    parser.add_argument("--claude-home", type=Path, default=os.getenv("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    parser.add_argument("--root", type=Path, metavar="DIR", help="Chỉ xem phiên của project này và các nhánh liên kết")


def print_stats(store, info):
    print("Workspace:", store.root)
    nodes = [n for trace in store.traces.values() for n in trace["nodes"]]
    for provider in ("codex", "claude"):
        group = [n for n in nodes if n["provider"] == provider]
        print(provider, "source:", info["sources"][provider], "nodes:", len(group),
              "usage records:", sum(n["requests"] for n in group),
              "tokens:", sum(n["usage"]["total"] for n in group if n["usage"]))
    print("roots:", len(store.sessions), "mixed:", sum(bool(s.get("cliCalls")) or len(s["providers"]) > 1 for s in store.sessions),
          "unresolved:", sum(s["unresolved"] for s in store.sessions), "unreadable:", info["failed"])


class DashboardServer(ThreadingHTTPServer):
    # Windows allows two processes to bind one address with SO_REUSEADDR.
    allow_reuse_address = os.name != "nt"


def _listen(port):
    if port is not None and not 0 <= port <= 65535:
        raise ValueError("Cổng phải nằm trong khoảng 0–65535.")
    for candidate in (port,) if port is not None else (*range(8765, 8776), 0):
        try:
            return DashboardServer(("127.0.0.1", candidate), Handler)
        except OSError as exc:
            if port is not None or candidate == 0 or exc.errno not in (errno.EADDRINUSE, errno.EACCES):
                raise


def serve(store, port, open_browser):
    with _listen(port) as http:
        http.store = store
        url = f"http://127.0.0.1:{http.server_port}/"
        print(f"AutoAI Monitor | {url} | Ctrl+C to stop", flush=True)
        if open_browser:
            webbrowser.open(url)
        try:
            http.serve_forever()
        except KeyboardInterrupt:
            pass
