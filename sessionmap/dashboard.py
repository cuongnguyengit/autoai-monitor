"""Loopback dashboard and common local CLI options. Assets work on disk and inside a zipapp."""
from __future__ import annotations

import errno
import gzip
import json
import os
import re
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .index import UUID
from .metrics import periods
from .store import Store

WEB = files("sessionmap").joinpath("web")
ASSETS = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
          "/chat.js": ("chat.js", "text/javascript"), "/chat.css": ("chat.css", "text/css"),
          **{"/"+name: (name, kind) for kind, names in (
              ("text/javascript", ("attachments.js", "controls.js", "outputs.js", "diagram.js", "mermaid.min.js", "theme.js",
                                   "map-layout.js", "map-details.js", "session-tree.js", "projects.js", "lineage.js",
                                   "manual-tree.js", "documents.js", "artifacts.js", "artifact-editor.min.js")),
              ("text/css", ("attachments.css", "controls.css", "outputs.css", "theme.css", "session-tree.css", "map-details.css",
                            "projects.css", "lineage.css", "documents.css", "artifacts.css")),
              ("text/html", ("diagram.html", "artifact.html")),
              ("text/plain", ("mermaid-license.txt", "artifact-editor-license.txt")))
             for name in names},
          "/map.svg": ("map.svg", "image/svg+xml"),
          "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
          "/sw.js": ("sw.js", "text/javascript"),
          **{"/" + p: (p, "image/png") for p in ("apple-touch-icon.png", "icon-192.png", "icon-512.png")},
          "/style.css": ("style.css", "text/css")}

_UNLOCK_NAME = "AutoAIUnlock"
_FOLDER_NAME = "AutoAIFolder"
_UNLOCK_TOKEN = re.compile(r"[0-9a-f]{64}")


def _browser_fields(value, *, reject=False):
    """Keep the private chat envelope off the browser JSON boundary."""
    if isinstance(value, dict):
        clean = {}
        for key, item in value.items():
            if key.startswith(("_unlock", "_upload")):
                if reject:
                    raise ValueError("Reserved field")
                continue
            clean[key] = _browser_fields(item, reject=reject)
        return clean
    if isinstance(value, (list, tuple)):
        return [_browser_fields(item, reject=reject) for item in value]
    return value


def _unlock_context(request, headers, origin):
    action, options = request.get("action"), request.get("options")
    if action == "unlockFull":
        hours, uid, otp = request.get("unlockHours"), request.get("id"), request.get("otp")
        if (set(request) != {"action", "provider", "id", "otp", "unlockHours"}
                or request["provider"] not in ("codex", "claude")
                or uid is not None and (not isinstance(uid, str) or not re.fullmatch(UUID, uid))
                or type(hours) is not int or hours not in (0, 4, 6, 8)
                or not isinstance(otp, str) or not re.fullmatch("[0-9]{6}", otp)):
            raise ValueError("Invalid unlock request")
    timed = (action == "send" and isinstance(options, dict) and options.get("permission") == "full"
             and ("unlockHours" in request or "useUnlock" in request))
    folder = action in ("document", "folderStatus", "unlockFolder", "lockFolder")
    if not folder and not timed and action not in ("otpStatus", "revokeUnlock", "unlockFull"):
        return
    # Only use identity already verified by authorized(). Loopback ignores forwarding headers.
    request["_unlockOrigin"] = origin
    pairs = (part.strip().partition("=") for line in headers.get_all("Cookie", []) for part in line.split(";"))
    cookie_name = _FOLDER_NAME if folder else _UNLOCK_NAME
    values = [value for name, _, value in pairs if name == cookie_name]
    if len(values) == 1 and _UNLOCK_TOKEN.fullmatch(values[0]):
        request["_unlockFolderCookie" if folder else "_unlockCookie"] = values[0]


def _unlock_header(request, result):
    if "_unlockOrigin" not in request or not isinstance(result, dict) or "error" in result:
        return None
    action = request.get("action")
    folder = action in ("unlockFolder", "lockFolder")
    seconds = result.get("folderSeconds" if folder else "unlockSeconds")
    if type(seconds) is not int:
        return None
    if action in ("revokeUnlock", "lockFolder") and seconds == 0:
        token = ""
    else:
        token = result.get("_unlockFolderCookie" if folder else "_unlockCookie")
        hours, otp = request.get("unlockHours"), request.get("otp")
        once = action == "unlockFull" and hours == 0
        if action == "unlockFull":
            issued = "job" not in result and result.get("unlockOnce") is once
        elif folder:
            issued = action == "unlockFolder" and bool(result.get("folder")) and request.get("folder") == result["folder"]
        else:
            issued = action == "send" and isinstance(result.get("job"), dict)
        if (not issued
                or not isinstance(otp, str) or not re.fullmatch("[0-9]{6}", otp) or request.get("useUnlock")
                or type(hours) is not int or (not once and hours not in (4, 6, 8))
                or not 0 < seconds <= (300 if once else hours * 3600)
                or not isinstance(token, str) or not _UNLOCK_TOKEN.fullmatch(token)):
            return None
    name = _FOLDER_NAME if folder else _UNLOCK_NAME
    return f"{name}={token}; Path=/api/chat; Max-Age={seconds}; HttpOnly; SameSite=Strict"


def authorized(headers, port):
    host = headers.get("Host", "").lower()
    return host in (f"127.0.0.1:{port}", f"localhost:{port}")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reject_post(self, status):
        # Closing a socket with unread upload data can reset the connection
        # before Windows clients receive the HTTP status. Drain at most one
        # allowed frame, without allocating or parsing an entire file.
        self.close_connection = True
        self.reply(status, {})
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not self.headers.get("Transfer-Encoding") and 0 < size <= 2 * 1024 * 1024:
                import time
                end = time.monotonic() + .5
                while size > 0 and (left := end - time.monotonic()) > 0:
                    self.connection.settimeout(left)
                    data = self.rfile.read1(min(size, 64 * 1024))
                    if not data:
                        break
                    size -= len(data)
        except (OSError, ValueError):
            pass

    def do_POST(self):
        dispatch = getattr(self.server, "chat", None)
        projects = self.path == "/api/projects"
        if projects and isinstance(self.server.store, Store):
            dispatch = self.server.store.edit_projects
        if not dispatch or self.path not in ("/api/chat", "/api/projects"):
            return self.reject_post(404)
        host = self.headers.get("Host", "").lower()
        origin = "http://" + host
        if (not authorized(self.headers, self.server.server_port)
                or self.headers.get("Origin", "").lower() != origin
                or self.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin"
                or self.headers.get("X-AutoAI-Chat") != "1"
                or self.headers.get_content_type() != "application/json"
                or self.headers.get("Transfer-Encoding")):
            return self.reject_post(403)
        try:
            self.connection.settimeout(20)
            length = int(self.headers.get("Content-Length", "0"))
            page_save = self.path == "/api/chat" and self.headers.get("X-AutoAI-Artifact") == "save"
            chunk = self.path == "/api/chat" and self.headers.get("X-AutoAI-Upload") == "chunk"
            limit = 2 * 1024 * 1024 if page_save else 1024 * 1024 + 1024 if chunk else 96 * 1024
            if not 0 < length <= limit:
                return self.reject_post(413)
            request = _browser_fields(json.loads(self.rfile.read(length).decode("utf-8")), reject=True)
            if not isinstance(request, dict):
                return self.reply(400, {})
            if (page_save != (request.get("action") == "artifactSave")
                    or chunk != (request.get("action") == "uploadChunk")):
                return self.reply(400, {})
            if projects:
                if request.get("action") != "projects":
                    return self.reply(400, {})
                result = dispatch(request)
            elif request.get("action") == "setupOtp":
                setup = getattr(self.server, "local_setup", None)
                if not setup or self.client_address[0] != "127.0.0.1":
                    return self.reply(403, {"error": "Chỉ thiết lập OTP trực tiếp trên PC chạy Chat."})
                result = setup()
            else:
                if request.get("action") in ("uploadStart", "uploadChunk", "uploadStatus", "uploadDrop") or request.get("uploads"):
                    request["_uploadOrigin"] = origin
                _unlock_context(request, self.headers, origin)
                result = dispatch(request)
            cookie = _unlock_header(request, result)
            if request.get("action") == "unlockFull":
                # Never report success to the UI unless a verified cookie accompanies it.
                if cookie:
                    result = {"unlockSeconds": result["unlockSeconds"], "unlockOnce": result["unlockOnce"]}
                else:
                    error = result.get("error") if isinstance(result, dict) else None
                    if not isinstance(error, str) or not error or request["otp"] in error or _UNLOCK_TOKEN.search(error):
                        error = "Không xác nhận được quyền truy cập. Hãy kiểm tra lại trạng thái OTP."
                    result = {"error": error}
            else:
                result = _browser_fields(result)
        except (ValueError, RecursionError, TypeError):
            return self.reply(400, {})
        except OSError:
            return self.reply(503, {"error": "Không kết nối được máy chạy CLI. Hãy kiểm tra máy nguồn."})
        try:
            self.reply(200, result, cookie=cookie)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def reply(self, code, data, kind="application/json", *, cookie=None):
        if not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()
        self.send_response(code)
        if cookie:
            self.send_header("Set-Cookie", cookie)
        if len(data) >= 4096 and "gzip" in self.headers.get("Accept-Encoding", "").lower().split(", "):
            data = gzip.compress(data, compresslevel=3)
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache" if self.path == "/sw.js" else "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        # The renderer is an opaque sandbox. Only its static scripts may be embedded there.
        renderer = self.path in ("/diagram.js", "/mermaid.min.js")
        self.send_header("Cross-Origin-Resource-Policy", "cross-origin" if renderer else "same-origin")
        if self.path == "/artifact.html":
            # The isolated reader is opt-in and receives only one document, never a Chat cookie.
            policy = ("sandbox allow-scripts; default-src 'none'; script-src 'unsafe-inline'; "
                      "style-src 'unsafe-inline'; img-src data:; font-src data:; "
                      "base-uri 'none'; form-action 'none'; frame-ancestors 'self'")
        elif self.path == "/diagram.html":
            policy = ("sandbox allow-scripts; default-src 'none'; script-src 'self'; "
                      "style-src 'unsafe-inline'; img-src data:; base-uri 'none'; frame-ancestors 'self'")
        else:
            policy = ("default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                      "manifest-src 'self'; worker-src 'self'; base-uri 'none'; object-src 'none'; frame-ancestors 'none'")
        self.send_header("Content-Security-Policy", policy)
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        port = self.server.server_port
        if self.path == "/healthz" and self.headers.get("Host") == f"127.0.0.1:{port}":
            return self.reply(200, {"ready": True})
        if not authorized(self.headers, port):
            return self.reply(403, {})
        route = urlsplit(self.path)
        store = self.server.store
        try:
            if route.path in ASSETS:
                name, kind = ASSETS[route.path]
                return self.reply(200, WEB.joinpath(name).read_bytes(), kind)
            if route.path == "/api/sessions":
                info = store.overview(background=True) if isinstance(store, Store) else store.overview()
                info["chatEnabled"] = bool(getattr(self.server, "chat", None))
                if info["chatEnabled"]:
                    from .artifact_setup import installed, port_for
                    info["artifacts"] = installed(store.root)
                    if info["artifacts"]:
                        info["artifactPort"] = port_for(store.root)
                info["canEditProjects"] = bool(info.get("projects") is not None and
                                               (isinstance(store, Store) or info["chatEnabled"]))
                if isinstance(store, Store):
                    info["periods"] = periods(store.traces.values())
                    info["sessionPeriods"] = {uid: periods([t]) for uid,t in store.traces.items()}
                return self.reply(200, info)
            if route.path == "/api/session":
                uid = parse_qs(route.query).get("id", [""])[0]
                data = store.traces.get(uid) if isinstance(store, Store) else store.get(uid)
                if data:
                    return self.reply(200, data)
            return self.reply(404, {})
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass


def add_local_options(parser, default_port=None):
    parser.add_argument("--port", type=int, default=default_port, help="Cổng HTTP trên 127.0.0.1")
    parser.add_argument("--open", action="store_true", default=True, help="Mở trình duyệt sau khi đọc log (mặc định)")
    parser.add_argument("--no-open", action="store_false", dest="open", help="Chỉ in địa chỉ, không mở trình duyệt")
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


def serve(store, port, open_browser, *, chat=None, local_setup=None):
    with _listen(port) as http:
        http.store = store
        http.chat = chat
        http.local_setup = local_setup
        url = f"http://127.0.0.1:{http.server_port}/"
        print(f"AutoAI Monitor | {url} | Ctrl+C to stop", flush=True)
        if open_browser:
            webbrowser.open(url)
        try:
            http.serve_forever()
        except KeyboardInterrupt:
            pass
