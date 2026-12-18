"""Local TOTP, bounded browser authorization and one-use CLI grants."""
from __future__ import annotations

import ctypes
import hashlib
import hmac
import math
import os
import re
import secrets
import sqlite3
import stat
import struct
import sys
import threading
import time
from contextlib import closing
from pathlib import Path

_NOT_READY = "Chưa thiết lập OTP. Hãy mở Monitor trên PC và chọn Thiết lập OTP."
_UNAVAILABLE = "Không thể xác minh OTP trên máy nguồn. Quyền toàn phần vẫn khóa."
_INVALID = "Mã OTP sai, đã dùng hoặc đã hết hạn. Hãy nhập mã mới."
_DENIED = "Không có xác nhận OTP hợp lệ cho lượt này."
_EXPIRED = "Phiên xác thực OTP đã hết hạn hoặc không hợp lệ. Hãy nhập mã mới."


class OtpError(RuntimeError):
    pass


def otp_supported() -> bool:
    return sys.platform in ("win32", "linux")


def _linux_state(path, *, create):
    """Check the directory chain and every SQLite file before opening a DB.

    Headless Linux has no guaranteed keyring. The seed is plaintext protected
    by the OS account, not by an encryption key kept alongside the database.
    Only the owner (or root) can change entries in the final directories.
    """
    if not path.is_absolute() or ".." in path.parts:
        raise OtpError(_UNAVAILABLE)
    uid = os.geteuid()
    flags = os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open("/", flags)
    try:
        parts = path.parent.parts[1:]
        for i, name in enumerate(parts):
            try:
                child = os.open(name, flags, dir_fd=fd)
            except FileNotFoundError:
                if not create:
                    raise
                try:
                    os.mkdir(name, 0o700, dir_fd=fd)
                except FileExistsError:
                    pass  # A simultaneous enrollment may have created it.
                child = os.open(name, flags, dir_fd=fd)
            os.close(fd)
            fd = child
            info = os.fstat(fd)
            mode = stat.S_IMODE(info.st_mode)
            if i >= len(parts) - 2:  # autoai-monitor/otp
                if info.st_uid != uid or mode != 0o700:
                    raise OtpError(_UNAVAILABLE)
            else:
                # Allow a system-owned sticky ancestor such as /tmp, never
                # a shared state directory or a writable non-sticky parent.
                state = i == len(parts) - 3
                sticky = not state and info.st_uid == 0 and mode & stat.S_ISVTX
                if (info.st_uid not in (uid, 0) or state and info.st_uid != uid
                        or mode & 0o022 and not sticky):
                    raise OtpError(_UNAVAILABLE)
        if create:
            try:
                new = os.open(path.name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                              0o600, dir_fd=fd)
            except FileExistsError:
                pass
            else:
                os.close(new)
        for suffix in ("", "-journal", "-wal", "-shm"):
            try:
                info = os.stat(path.name + suffix, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                if suffix:
                    continue
                raise
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != uid
                    or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1):
                raise OtpError(_UNAVAILABLE)
    finally:
        os.close(fd)


def _totp(secret, step):
    digest = hmac.digest(secret, struct.pack(">Q", step), "sha1")
    offset = digest[-1] & 15
    number = int.from_bytes(digest[offset:offset+4], "big") & 0x7fffffff
    return f"{number % 1_000_000:06d}"


def _match(secret, text, now):
    if not isinstance(text, str) or not re.fullmatch(r"[0-9]{6}", text):
        return -1
    step = int(now // 30)
    return max((n for n in (step-1, step, step+1)
                if n >= 0 and hmac.compare_digest(_totp(secret, n), text)), default=-1)


def _dpapi(data, entropy, *, decrypt=False):
    """CryptProtectData defaults to the current Windows user. Never ask for UI."""
    from ctypes import wintypes as wt

    class Blob(ctypes.Structure):
        _fields_ = [("size", wt.DWORD), ("addr", ctypes.c_void_p)]

    if os.name != "nt":
        raise OtpError(_UNAVAILABLE)
    lib = ctypes.WinDLL("crypt32", use_last_error=True)
    free = ctypes.WinDLL("kernel32", use_last_error=True).LocalFree
    free.argtypes, free.restype = [ctypes.c_void_p], ctypes.c_void_p
    func = lib.CryptUnprotectData if decrypt else lib.CryptProtectData
    pointer = ctypes.POINTER(Blob)
    func.argtypes = [pointer, ctypes.c_void_p, pointer, ctypes.c_void_p, ctypes.c_void_p, wt.DWORD, pointer]
    func.restype = wt.BOOL
    src, extra = ctypes.create_string_buffer(data), ctypes.create_string_buffer(entropy)
    source, salt = Blob(len(data), ctypes.addressof(src)), Blob(len(entropy), ctypes.addressof(extra))
    dest = Blob()
    if not func(ctypes.byref(source), None, ctypes.byref(salt), None, None, 1, ctypes.byref(dest)):
        raise OtpError(_UNAVAILABLE)
    try:
        return ctypes.string_at(dest.addr, dest.size)
    finally:
        ctypes.memset(dest.addr, 0, dest.size)
        free(dest.addr)


class _Grant:
    __slots__ = ("context", "expires", "wall_expires", "lock")

    def __init__(self, provider, cwd, session, *, deadlines=None):
        self.context = (provider, Path(cwd).resolve(), session)
        self.expires = time.monotonic() + 30
        self.wall_expires = None
        if deadlines:
            self.expires = min(self.expires, deadlines[0])
            self.wall_expires = deadlines[1]
        self.lock = threading.Lock()


def require_grant(grant, provider, cwd, session_id):
    # Adapter entry point: never accept serialized flags or reuse a consumed grant.
    if type(grant) is not _Grant:
        raise OtpError(_DENIED)
    with grant.lock:
        context, grant.context = grant.context, None
        if (time.monotonic() >= grant.expires
                or grant.wall_expires is not None and time.time() >= grant.wall_expires
                or context != (provider, Path(cwd).resolve(), session_id)):
            raise OtpError(_DENIED)


class _BrowserWindows:
    """One Chat's in-memory browser windows. All operations run under Chat.lock."""

    def __init__(self, root):
        self.root = Path(root).resolve()
        self._scope = hashlib.sha256(os.path.normcase(str(self.root)).encode()).digest()
        self._deadlines = {}

    def _digest(self, origin, cookie):
        # Origin includes the authenticated identity on the private relay. The
        # HTTP boundary supplies both values, never the submitted JSON body.
        if (not isinstance(origin, str) or not origin.strip()
                or not isinstance(cookie, str) or not re.fullmatch("[0-9a-f]{64}", cookie)):
            return None
        return hashlib.sha256(self._scope + origin.encode() + cookie.encode("ascii")).digest()

    def _prune(self):
        mono, wall = time.monotonic(), time.time()
        self._deadlines = {key: d for key, d in self._deadlines.items() if mono < d[0] and wall < d[1]}
        return mono, wall

    def remaining(self, origin, cookie):
        mono, wall = self._prune()
        deadlines = self._deadlines.get(self._digest(origin, cookie))
        return math.ceil(min(deadlines[0] - mono, deadlines[1] - wall)) if deadlines else 0

    def revoke(self, origin, cookie):
        self._deadlines.pop(self._digest(origin, cookie), None)

    def clear(self):
        self._deadlines.clear()

    def _issue(self, origin, cookie, duration, scope=None):
        fresh = secrets.token_hex(32)
        key = self._digest(origin, fresh)
        if key is None:
            raise OtpError(_DENIED)
        mono, wall = self._prune()
        self.revoke(origin, cookie)
        self._deadlines[key] = (mono + duration, wall + duration, scope)
        return fresh, duration


class FolderWindows(_BrowserWindows):
    """Read-only document grants have their own cookie and never mint CLI grants."""

    def status(self, req, gate):
        origin, cookie = req.get("_unlockOrigin"), req.get("_unlockFolderCookie")
        seconds = self.remaining(origin, cookie)
        if not seconds or not gate or not gate.configured():
            self.revoke(origin, cookie)
            return {"folderSeconds": 0}
        return {"folderSeconds": seconds, "folder": self._deadlines[self._digest(origin, cookie)][2]}

    def issue(self, gate, req, folder):
        origin, hours, otp = req.get("_unlockOrigin"), req.get("unlockHours"), req.get("otp")
        if (not isinstance(origin, str) or not origin.strip() or not folder or folder != req.get("folder")
                or type(hours) is not int or hours not in (4, 6, 8) or "useUnlock" in req):
            raise OtpError("Yêu cầu mở thư mục không hợp lệ.")
        if not gate or not gate.configured():
            raise OtpError(_NOT_READY)
        if not isinstance(otp, str) or not re.fullmatch("[0-9]{6}", otp):
            raise OtpError("Nhập mã OTP gồm 6 chữ số.")
        gate.verify(otp)
        token, duration = self._issue(origin, req.get("_unlockFolderCookie"), hours * 3600, folder)
        return {"_unlockFolderCookie": token, "folderSeconds": duration, "folder": folder}


class UnlockWindows(_BrowserWindows):
    def status(self, req):
        origin, cookie = req.get("_unlockOrigin"), req.get("_unlockCookie")
        seconds = self.remaining(origin, cookie)
        status = {"unlockSeconds": seconds}
        if seconds:
            scope = self._deadlines[self._digest(origin, cookie)][2]
            if scope is not None:
                provider, _, session = scope
                status.update(unlockOnce=True, unlockMatches=(
                    req.get("provider") == provider and "id" in req and req["id"] == session))
        return status

    def issue(self, gate, req, cwd):
        """Verify now, without minting an adapter grant or starting a turn."""
        origin, cookie = req.get("_unlockOrigin"), req.get("_unlockCookie")
        provider, hours, code = req.get("provider"), req.get("unlockHours"), req.get("otp")
        cwd = Path(cwd).resolve()
        if (not isinstance(origin, str) or not origin.strip() or provider not in ("codex", "claude")
                or getattr(gate, "root", self.root) != self.root
                or not cwd.is_relative_to(self.root) or not cwd.is_dir() or "id" not in req
                or type(hours) is not int or hours not in (0, 4, 6, 8) or "useUnlock" in req):
            raise OtpError(_DENIED)
        if not gate or not gate.configured():
            raise OtpError(_NOT_READY)
        if not isinstance(code, str) or not re.fullmatch("[0-9]{6}", code):
            raise OtpError("Nhập mã OTP gồm 6 chữ số.")
        gate.verify(code)
        # A zero-hour selection authorizes just this target for up to five
        # minutes. Timed windows retain their existing workspace-wide scope.
        scope = (provider, cwd, req["id"]) if hours == 0 else None
        fresh, seconds = self._issue(origin, cookie, 300 if scope else hours * 3600, scope)
        return {"_unlockCookie": fresh, "unlockSeconds": seconds, "unlockOnce": scope is not None}

    def authorize(self, gate, req, provider, cwd, session):
        if provider not in ("codex", "claude") or not Path(cwd).resolve().is_relative_to(self.root):
            raise OtpError(_DENIED)
        origin, cookie = req.get("_unlockOrigin"), req.get("_unlockCookie")
        if "useUnlock" in req:
            if req["useUnlock"] is not True or "otp" in req or "unlockHours" in req:
                raise OtpError(_DENIED)
            self._prune()
            key = self._digest(origin, cookie)
            deadlines = self._deadlines.get(key)
            if not deadlines or not gate.configured():
                raise OtpError(_EXPIRED)
            scope = deadlines[2]
            if scope is not None:
                if scope != (provider, Path(cwd).resolve(), session):
                    raise OtpError(_DENIED)
                # Chat.lock covers all send checks, this consumption and job
                # creation. A second request can never obtain the same grant.
                del self._deadlines[key]
            return _Grant(provider, cwd, session, deadlines=deadlines), {}

        hours = req.get("unlockHours")
        if "unlockHours" in req and (type(hours) is not int or hours not in (4, 6, 8)
                                     or not isinstance(origin, str) or not origin.strip()):
            raise OtpError(_DENIED)
        code = req.get("otp")
        if not isinstance(code, str) or not re.fullmatch("[0-9]{6}", code):
            raise OtpError("Nhập mã OTP gồm 6 chữ số cho đúng lượt này.")
        grant = gate.authorize(code, provider, cwd, session)
        if type(grant) is not _Grant:
            raise OtpError(_DENIED)
        if hours is None:
            return grant, {}

        # Rotate only after successful verification. Never store or reissue the raw token.
        fresh, duration = self._issue(origin, cookie, hours * 3600)
        return grant, {"_unlockCookie": fresh, "unlockSeconds": duration}


class OtpGate:
    def __init__(self, root):
        if not otp_supported():
            raise OtpError(_UNAVAILABLE)
        self.root = Path(root).resolve()
        self.scope = hashlib.sha256(os.path.normcase(str(self.root)).encode("utf-8")).digest()
        self._linux = sys.platform == "linux"
        if self._linux:
            state = Path(os.environ.get("XDG_STATE_HOME", ""))
            if not state.is_absolute():
                state = Path.home() / ".local" / "state"
            directory = state / "autoai-monitor" / "otp"
        else:
            directory = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "AutoAI" / "Monitor"
        self.path = directory / ("otp-" + self.scope.hex()[:24] + ".db")

    def _connect(self, mode):
        if self._linux:
            _linux_state(self.path, create=mode == "rwc")
            # The private file was pre-created with 0600. Never let SQLite
            # create it with the ambient umask if it disappears.
            if mode == "rwc":
                mode = "rw"
        elif mode == "rwc":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        elif not self.path.is_file():
            raise FileNotFoundError()
        return closing(sqlite3.connect(self.path.as_uri() + "?mode=" + mode, uri=True,
                                       timeout=.5 if mode == "ro" else 3))

    def configured(self):
        try:
            with self._connect("ro") as db:
                if self._linux:
                    return db.execute("SELECT 1 FROM enrollment WHERE id=1 "
                                      "AND length(secret)=52 AND substr(secret,1,32)=?",
                                      (self.scope,)).fetchone() is not None
                return db.execute("SELECT 1 FROM enrollment WHERE id=1").fetchone() is not None
        except (OtpError, OSError, ValueError, sqlite3.Error):
            return False

    def enroll(self, secret, code):
        if not isinstance(secret, bytes) or len(secret) != 20:
            raise OtpError(_UNAVAILABLE)
        step = _match(secret, code, time.time())
        if step < 0:
            raise OtpError("Mã xác nhận chưa đúng. Kiểm tra đồng hồ và nhập mã mới.")
        # The Linux prefix detects a database accidentally copied to another
        # workspace. It is not a secret or a substitute for filesystem security.
        stored = self.scope + secret if self._linux else _dpapi(secret, self.scope)
        try:
            with self._connect("rwc") as db, db:
                db.execute("BEGIN IMMEDIATE")
                db.execute("CREATE TABLE IF NOT EXISTS enrollment (id INTEGER PRIMARY KEY CHECK(id=1), "
                           "secret BLOB NOT NULL, used INTEGER NOT NULL, failures INTEGER NOT NULL, "
                           "blocked_until INTEGER NOT NULL)")
                db.execute("INSERT INTO enrollment VALUES(1,?,?,0,0)", (stored, step))
        except sqlite3.IntegrityError:
            raise OtpError("Project đã có khóa OTP. Không ghi đè khóa hiện có.") from None
        except (sqlite3.Error, OSError):
            raise OtpError(_UNAVAILABLE) from None

    def authorize(self, code, provider, cwd, session):
        if provider not in ("codex", "claude") or not Path(cwd).resolve().is_relative_to(self.root):
            raise OtpError(_DENIED)
        self.verify(code)
        return _Grant(provider, cwd, session)

    def verify(self, code):
        """Consume the same OTP step and attempt budget for both kinds of authorization."""
        try:
            # Serialize attempts across concurrent requests and restarts. Commit a
            # valid time step before the CLI starts, even if the turn later fails.
            with self._connect("rw") as db, db:
                db.execute("BEGIN IMMEDIATE")
                row = db.execute("SELECT secret,used,failures,blocked_until FROM enrollment WHERE id=1").fetchone()
                if not row:
                    raise OtpError(_NOT_READY)
                stored, used, failures, blocked = row
                now = int(time.time())
                if now < blocked:
                    raise OtpError(f"Đã nhập sai nhiều lần. Thử lại sau {blocked-now} giây.")
                if self._linux:
                    if not isinstance(stored, bytes) or not stored.startswith(self.scope):
                        raise OtpError(_UNAVAILABLE)
                    secret = stored[len(self.scope):]
                else:
                    secret = _dpapi(stored, self.scope, decrypt=True)
                if len(secret) != 20:
                    raise OtpError(_UNAVAILABLE)
                step = _match(secret, code, now)
                if step >= 0 and step > used:
                    db.execute("UPDATE enrollment SET used=?, failures=0, blocked_until=0 WHERE id=1", (step,))
                else:
                    locked = failures >= 4
                    db.execute("UPDATE enrollment SET failures=?, blocked_until=? WHERE id=1",
                               (0 if locked else failures+1, now+120 if locked else 0))
            if step < 0 or step <= used:
                raise OtpError("OTP đã tạm khóa 2 phút do nhập sai nhiều lần." if locked else _INVALID)
        except FileNotFoundError:
            raise OtpError(_NOT_READY) from None
        except (sqlite3.Error, OSError, ValueError, TypeError):
            raise OtpError(_UNAVAILABLE) from None
