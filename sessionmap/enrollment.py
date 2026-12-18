"""Local OTP setup. Only an interactive Linux CLI may fall back to a terminal."""
from __future__ import annotations

from pathlib import Path
import queue
import subprocess
import sys
import threading

from . import full_access, otp_setup
from .full_access import OtpError


_LINUX = sys.platform == "linux"
_UNSUPPORTED = "Thiết lập OTP cần Windows hoặc Linux trên máy nguồn."
_FAILED = "Không mở được trình thiết lập OTP. Hãy chạy lại Monitor với --setup-otp trong thư mục dự án."
_TERMINAL = ("Trong terminal riêng tại thư mục dự án, chạy autoai-monitor --setup-otp. "
             "Nếu dùng npx hoặc .pyz, thay --chat bằng --setup-otp.")
_ERRORS = {"tk": otp_setup.NO_TK, "display": otp_setup.NO_DISPLAY, "failed": _FAILED}
_START = ("import sys;sys.path.insert(0,sys.argv[1]);from pathlib import Path;"
          "from sessionmap.enrollment import _child;_child(Path(sys.argv[2]))")


def setup_otp(root: Path, *, _ready=None):
    """The web child has a readiness pipe, never a terminal enrollment path."""
    if not full_access.otp_supported():
        raise OtpError(_UNSUPPORTED)
    try:
        try:
            otp_setup.enroll(root, ready=_ready)
        except OtpError as exc:
            if not _LINUX or _ready is not None or str(exc) not in (otp_setup.NO_TK, otp_setup.NO_DISPLAY):
                raise
            otp_setup.enroll_terminal(root)
    except Exception as exc:
        if isinstance(exc, OtpError) and str(exc) in (*_ERRORS.values(), *otp_setup.TERMINAL_ERRORS):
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
        if not full_access.otp_supported() or gate is None:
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
                message = _ERRORS.get(status, _FAILED)
                return {"error": message + " " + _TERMINAL if _LINUX else message}
            except (OSError, RuntimeError, subprocess.SubprocessError):
                return {"error": _TERMINAL if _LINUX else _FAILED}

    return launch
