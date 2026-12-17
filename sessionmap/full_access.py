"""Windows-local TOTP, bounded browser authorization and one-use CLI grants."""
from __future__ import annotations

import ctypes
import hashlib
import hmac
import math
import os
import re
import secrets
import sqlite3
import struct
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

    def _issue(self, origin, cookie, hours, scope=None):
        fresh = secrets.token_hex(32)
        key = self._digest(origin, fresh)
        if key is None:
            raise OtpError(_DENIED)
        duration = hours * 3600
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
        token, duration = self._issue(origin, req.get("_unlockFolderCookie"), hours, folder)
        return {"_unlockFolderCookie": token, "folderSeconds": duration, "folder": folder}


class UnlockWindows(_BrowserWindows):
    def authorize(self, gate, req, provider, cwd, session):
        if provider not in ("codex", "claude") or not Path(cwd).resolve().is_relative_to(self.root):
            raise OtpError(_DENIED)
        origin, cookie = req.get("_unlockOrigin"), req.get("_unlockCookie")
        if "useUnlock" in req:
            if req["useUnlock"] is not True or "otp" in req or "unlockHours" in req:
                raise OtpError(_DENIED)
            self._prune()
            deadlines = self._deadlines.get(self._digest(origin, cookie))
            if not deadlines or not gate.configured():
                raise OtpError(_EXPIRED)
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
        fresh, duration = self._issue(origin, cookie, hours)
        return grant, {"_unlockCookie": fresh, "unlockSeconds": duration}


class OtpGate:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.scope = hashlib.sha256(os.path.normcase(str(self.root)).encode("utf-8")).digest()
        self.path = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "AutoAI" / "Monitor" / (
            "otp-" + self.scope.hex()[:24] + ".db")

    def configured(self):
        try:
            if not self.path.is_file():
                return False
            with closing(sqlite3.connect(self.path.as_uri()+"?mode=ro", uri=True, timeout=.5)) as db:
                return db.execute("SELECT 1 FROM enrollment WHERE id=1").fetchone() is not None
        except (OSError, ValueError, sqlite3.Error):
            return False

    def enroll(self, secret, code):
        if not isinstance(secret, bytes) or len(secret) != 20:
            raise OtpError(_UNAVAILABLE)
        step = _match(secret, code, time.time())
        if step < 0:
            raise OtpError("Mã xác nhận chưa đúng. Kiểm tra đồng hồ và nhập mã mới.")
        protected = _dpapi(secret, self.scope)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(self.path, timeout=3)) as db, db:
                db.execute("BEGIN IMMEDIATE")
                db.execute("CREATE TABLE IF NOT EXISTS enrollment (id INTEGER PRIMARY KEY CHECK(id=1), "
                           "secret BLOB NOT NULL, used INTEGER NOT NULL, failures INTEGER NOT NULL, "
                           "blocked_until INTEGER NOT NULL)")
                db.execute("INSERT INTO enrollment VALUES(1,?,?,0,0)", (protected, step))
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
            if not self.path.is_file():
                raise OtpError(_NOT_READY)
            # Serialize attempts across concurrent requests and restarts. Commit a
            # valid time step before the CLI starts, even if the turn later fails.
            with closing(sqlite3.connect(self.path.as_uri()+"?mode=rw", uri=True, timeout=3)) as db, db:
                db.execute("BEGIN IMMEDIATE")
                row = db.execute("SELECT secret,used,failures,blocked_until FROM enrollment WHERE id=1").fetchone()
                if not row:
                    raise OtpError(_NOT_READY)
                encrypted, used, failures, blocked = row
                now = int(time.time())
                if now < blocked:
                    raise OtpError(f"Đã nhập sai nhiều lần. Thử lại sau {blocked-now} giây.")
                secret = _dpapi(encrypted, self.scope, decrypt=True)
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
        except (sqlite3.Error, OSError, ValueError, TypeError):
            raise OtpError(_UNAVAILABLE) from None
