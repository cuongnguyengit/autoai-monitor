"""Local Windows OTP setup, directly or from the loopback dashboard."""
from __future__ import annotations

import os
from pathlib import Path
import queue
import subprocess
import sys
import threading

from . import otp_setup
from .full_access import OtpError


_WINDOWS = os.name == "nt"
_UNSUPPORTED = ("Thiết lập OTP cần Windows và Python có Tcl/Tk. "
                "Khóa được bảo vệ bằng tài khoản Windows hiện tại.")
_FAILED = ("Không mở được cửa sổ thiết lập OTP. Hãy thử chạy Monitor với "
           "--setup-otp trong cùng thư mục dự án trên Windows.")
_ERRORS = {"tk": otp_setup.NO_TK, "display": otp_setup.NO_DISPLAY, "failed": _FAILED}
_START = ("import sys;sys.path.insert(0,sys.argv[1]);from pathlib import Path;"
          "from sessionmap.enrollment import _child;_child(Path(sys.argv[2]))")


def setup_otp(root: Path, *, _ready=None):
    """Interactive --setup-otp. The QR and confirmation stay inside Tk."""
    if not _WINDOWS:
        raise OtpError(_UNSUPPORTED)
    try:
        otp_setup.enroll(root, ready=_ready)
    except Exception as exc:
        if isinstance(exc, OtpError) and str(exc) in _ERRORS.values():
            raise
        raise OtpError(_FAILED) from None


def _child(root):
    # Only a fixed status word crosses this pipe. Never pass on Tk diagnostics.
    try:
        setup_otp(root, _ready=lambda: print("ready", flush=True))
    except OtpError as exc:
        print(next((code for code, message in _ERRORS.items() if str(exc) == message), "failed"), flush=True)


def _startup(process):
    # Anonymous Windows pipes cannot be used with select(). Bound the wait
    # even if Python or Tk hangs before the first window is displayed.
    result = queue.Queue()

    def read():
        with process.stdout as pipe:
            try:
                result.put(pipe.readline(16).strip().decode("ascii"))
            except (OSError, ValueError):
                result.put("failed")

    threading.Thread(target=read, daemon=True).start()
    try:
        return result.get(timeout=8)
    except queue.Empty:
        return "failed"


def setup_launcher(root: Path, gate):
    """Return a per-dashboard, single-window launcher for POST setupOtp."""
    lock = threading.Lock()
    window = None

    def launch():
        nonlocal window
        if not _WINDOWS or gate is None:
            return {"error": _UNSUPPORTED}
        with lock:
            if gate.configured():
                return {"configured": True}
            if window is not None and window.poll() is None:
                return {"opened": True}
            # parents[1] is the source tree or the zipapp itself.
            source = Path(__file__).resolve().parents[1]
            try:
                process = subprocess.Popen(
                    [sys.executable, "-I", "-S", "-B", "-X", "utf8", "-c", _START, str(source), str(root)],
                    cwd=source.parent if source.is_file() else source, stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                status = _startup(process)
                if status == "ready" and process.poll() is None:
                    window = process
                    return {"opened": True}
                if process.poll() is None:
                    process.kill()
                process.wait(timeout=2)
                return {"error": _ERRORS.get(status, _FAILED)}
            except (OSError, RuntimeError, subprocess.SubprocessError):
                return {"error": _FAILED}

    return launch
