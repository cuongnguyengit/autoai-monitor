"""Local, interactive TOTP enrollment. No web view, files, or external QR service."""
from __future__ import annotations

import base64
import hashlib
import os
import secrets
import select
import sys
import time
from pathlib import Path
from urllib.parse import quote, urlencode

from ._qrcodegen import QrCode
from .full_access import OtpGate, OtpError, _match


_ISSUER = "AutoAI Monitor"
_ACCENT, _INK, _MUTED = "#5145cf", "#1b2036", "#525b75"
_ERROR = "Không thể thiết lập OTP. Hãy đóng cửa sổ rồi thử lại trên máy nguồn."
if sys.platform == "linux":
    NO_TK = "Python thiếu Tkinter. Trên Ubuntu, có thể cài python3-tk để dùng cửa sổ QR."
    NO_DISPLAY = "Không mở được giao diện Tk trên máy nguồn."
else:
    NO_TK = ("Python trên máy này thiếu Tkinter. Mở trình cài Python cho Windows, "
             "chọn Modify và bật Tcl/Tk and IDLE, rồi mở lại Monitor.")
    NO_DISPLAY = ("Không mở được giao diện Tk. Hãy chạy Monitor trong phiên đăng nhập Windows "
                  "có màn hình và kiểm tra thành phần Tcl/Tk của Python.")
NO_TTY = "Hãy chạy --setup-otp trong terminal tương tác riêng, không chuyển hướng đầu vào hoặc đầu ra."
TOO_SMALL = "Hãy mở rộng terminal lên ít nhất 50 cột và 24 dòng rồi chạy lại --setup-otp."
EXPIRED = "Đã hết 5 phút. Hãy chạy lại --setup-otp để tạo mã QR mới."
CANCELLED = "Đã hủy thiết lập OTP."
SAVE_FAILED = ("Không lưu được OTP. Kiểm tra quyền của XDG_STATE_HOME (mặc định ~/.local/state) "
               "và các thư mục cha. Không dùng thư mục cho phép người khác ghi.")
TERMINAL_ERRORS = (NO_TTY, TOO_SMALL, EXPIRED, CANCELLED, SAVE_FAILED)


def _symbol(name, secret, *, compact=False):
    name = name.replace(":", " ")
    params = {"secret": base64.b32encode(secret).decode("ascii").rstrip("="), "issuer": _ISSUER}
    if compact:
        # TOTP defaults are SHA1, 6 digits, 30 s. A 106-byte URI fits a
        # version-5 QR with quiet zone and prompt even on an 80 x 24 TTY.
        label = quote(name, safe="")
        if len(label) > 27:
            suffix = "-" + hashlib.sha256(name.encode()).hexdigest()[:6]
            while len(quote(name, safe="")) > 20:
                name = name[:-1]
            label = quote(name, safe="") + suffix
    else:
        label = quote(_ISSUER, safe="") + ":" + quote(name, safe="")
        params.update(algorithm="SHA1", digits=6, period=30)
    uri = f"otpauth://totp/{label}?{urlencode(params, quote_via=quote)}"
    return QrCode.encode_text(uri, QrCode.Ecc.LOW if compact else QrCode.Ecc.MEDIUM)


def _terminal_qr(qr):
    # Two square modules per character, black on white regardless of theme.
    # Out-of-bounds modules form a four-module white quiet zone on every edge.
    end = qr.get_size() + 4
    return "".join("\033[30;107m" + "".join(
        " ▀▄█"[qr.get_module(x, y) + 2 * qr.get_module(x, y + 1)]
        for x in range(-4, end)) + "\033[0m\r\n" for y in range(-4, end, 2))


def enroll_terminal(root: Path) -> None:
    """Linux CLI only. Never let a pipe, log file or echoing reader see the QR or code."""
    streams = (sys.stdin, sys.stdout, sys.stderr)
    if not all(s and s.isatty() for s in streams) or len({os.ttyname(s.fileno()) for s in streams}) != 1:
        raise OtpError(NO_TTY)
    import termios

    fd = sys.stdin.fileno()
    gate = OtpGate(root)
    message = "Dự án đã có OTP. Giữ nguyên khóa hiện tại."
    if gate.configured():
        print(message)
        return
    width, height = os.get_terminal_size(sys.stdout.fileno())
    if (width and width < 50) or (height and height < 24):
        raise OtpError(TOO_SMALL)
    previous = termios.tcgetattr(fd)
    hidden = previous.copy()
    hidden[3] = (hidden[3] | termios.ICANON) & ~(termios.ECHO | termios.ECHONL)
    deadline = time.monotonic() + 300
    try:
        termios.tcsetattr(fd, termios.TCSAFLUSH, hidden)
        secret = secrets.token_bytes(20)
        qr = _symbol(root.name or "Workspace", secret, compact=True)
        # The alternate screen is erased on success, cancel, timeout or failure.
        print("\033[?1049h\033[2J\033[H" + _terminal_qr(qr), end="")
        prompt = "Quét QR trong 5 phút."
        while True:
            print(f"\r\033[K{prompt} OTP (6 số): ", end="", flush=True)
            left = deadline - time.monotonic()
            if left <= 0 or not select.select([fd], [], [], left)[0]:
                raise OtpError(EXPIRED)
            code = os.read(fd, 4096)
            if time.monotonic() >= deadline:
                raise OtpError(EXPIRED)
            if not code or not code.endswith(b"\n"):
                raise OtpError(CANCELLED)
            if len(code) != 7 or not code[:-1].isdigit():
                prompt = "Cần đúng 6 chữ số."
                continue
            if gate.configured():
                break
            text = code[:-1].decode("ascii")
            if _match(secret, text, time.time()) < 0:
                prompt = "Mã chưa đúng. Thử lại."
                continue
            try:
                gate.enroll(secret, text)
            except OtpError:
                if gate.configured():
                    break
                raise OtpError(SAVE_FAILED) from None
            message = "Đã thiết lập OTP. Hãy đợi mã mới trước khi chọn Toàn quyền."
            break
    except KeyboardInterrupt:
        raise OtpError(CANCELLED) from None
    finally:
        try:
            print("\033[0m\033[2J\033[H\033[?1049l", end="", flush=True)
        finally:
            termios.tcsetattr(fd, termios.TCSAFLUSH, previous)
    print(message)


def _draw(canvas, name, secret, width):
    qr = _symbol(name, secret)
    size = qr.get_size()
    # Integer pixel modules and a four-module quiet zone keep the symbol sharp
    # on fractional Windows display scales. Only geometry reaches Tk.
    unit = max(1, width // (size + 8))
    edge = (size + 8) * unit
    canvas.configure(width=edge, height=edge)
    for y in range(size):
        start = None
        for x in range(size + 1):
            if x < size and qr.get_module(x, y):
                if start is None:
                    start = x
            elif start is not None:
                canvas.create_rectangle((start+4)*unit, (y+4)*unit, (x+4)*unit, (y+5)*unit,
                                        fill="#111223", outline="")
                start = None


def enroll(root: Path, *, ready=None) -> None:
    """Show the wizard on the source PC. Only OtpGate may commit a verified key."""
    try:
        import tkinter as tk
    except ImportError:
        raise OtpError(NO_TK) from None
    gate = OtpGate(root)
    name = root.name or "Workspace"
    try:
        win = tk.Tk()
    except tk.TclError:
        raise OtpError(NO_DISPLAY) from None
    win.withdraw()
    win.title("Thiết lập OTP · " + _ISSUER)
    win.configure(bg="white")
    win.resizable(False, False)
    scale = win.winfo_fpixels("1i") / 96
    deadline = time.monotonic() + 300
    secret = entry = None

    def px(n):
        return round(n * scale)

    def label(parent, text, size=10, color=_INK, bold=False, **opts):
        return tk.Label(parent, text=text, fg=color, bg="white", justify="left", anchor="w",
                        font=("Segoe UI", size, "bold" if bold else "normal"), padx=0, pady=0, **opts)

    def close():
        nonlocal secret
        secret = None
        win.destroy()

    def tick():
        left = int(deadline - time.monotonic() + .999)
        if left <= 0:
            close()
            return
        timer.configure(text=f"Tự đóng sau {left//60}:{left%60:02d}")
        win.after(1000, tick)

    def center():
        win.update_idletasks()
        x = max(0, (win.winfo_screenwidth() - win.winfo_reqwidth()) // 2)
        y = max(0, (win.winfo_screenheight() - win.winfo_reqheight()) // 2)
        win.geometry(f"+{x}+{y}")

    def message(title, text, color=_INK):
        nonlocal secret, entry
        secret = entry = None
        win.unbind("<Return>")
        for widget in body.winfo_children():
            widget.destroy()
        heading.configure(text=title, fg=color)
        label(body, text, 11, wraplength=px(395)).pack(anchor="w")
        primary.pack_forget()
        cancel.configure(text="Đóng")
        center()

    def configured():
        message("OTP đã được thiết lập", "Dự án này đã có mã xác thực. Bạn có thể dùng mã hiện tại "
                "trong ứng dụng xác thực khi chọn Toàn quyền.", "#13704e")

    def confirm():
        if time.monotonic() >= deadline:
            close()
            return
        if secret is None or entry is None:
            return
        if gate.configured():
            configured()
            return
        code = entry.get()
        entry.delete(0, "end")
        if len(code) != 6:
            feedback.configure(text="Hãy nhập đủ 6 chữ số.")
            entry.focus_set()
            return
        if _match(secret, code, time.time()) < 0:
            feedback.configure(text="Mã chưa đúng. Kiểm tra đồng hồ và nhập mã mới.")
            entry.focus_set()
            return
        try:
            gate.enroll(secret, code)
        except OtpError as error:
            if gate.configured():
                configured()
                return
            feedback.configure(text=SAVE_FAILED if sys.platform == "linux" else str(error))
            entry.focus_set()
            return
        message("Đã bật xác thực OTP", "Mã vừa nhập đã được dùng để xác nhận. Hãy đợi mã 6 số tiếp theo "
                "trước khi chọn Toàn quyền trong Monitor.", "#13704e")

    def start():
        nonlocal secret, entry, feedback
        if time.monotonic() >= deadline:
            close()
            return
        if secret is not None:
            return
        if gate.configured():
            configured()
            return
        secret = secrets.token_bytes(20)
        intro.destroy()
        heading.configure(text="Quét mã QR để bật OTP")
        canvas = tk.Canvas(body, bg="white", highlightthickness=0, borderwidth=0)
        _draw(canvas, name, secret, px(262))
        canvas.pack(side="left", padx=(0, px(22)))
        form = tk.Frame(body, bg="white")
        form.pack(side="left")
        label(form, "Mở ứng dụng xác thực, chọn thêm tài khoản rồi quét mã bên cạnh. "
              "Giữ mã QR này riêng tư.", wraplength=px(245)).pack(anchor="w")
        label(form, "Mã xác nhận gồm 6 số", bold=True).pack(anchor="w", pady=(px(16), px(5)))
        validate = win.register(lambda value: len(value) <= 6 and (not value or value.isascii() and value.isdigit()))
        entry = tk.Entry(form, justify="center", show="•", width=12, font=("Consolas", 17, "bold"),
                         bg="#f8f9fe", fg=_INK, relief="flat", highlightthickness=px(2),
                         highlightbackground="#d9ddea", highlightcolor=_ACCENT, exportselection=False,
                         validate="key", validatecommand=(validate, "%P"))
        entry.pack(anchor="w", ipady=px(5))
        for event in ("<<Copy>>", "<<Cut>>"):
            entry.bind(event, lambda _: "break")
        feedback = label(form, "", color="#a02131", wraplength=px(245))
        feedback.pack(anchor="w", pady=(px(6), 0))
        primary.configure(text="Xác nhận", command=confirm)
        win.bind("<Return>", lambda _: confirm())
        center()
        entry.focus_set()

    # Tk's default callback handler writes exception details to stderr.
    win.report_callback_exception = lambda *_: message("Chưa hoàn tất", _ERROR, "#a02131")
    win.protocol("WM_DELETE_WINDOW", close)
    win.bind("<Escape>", lambda _: close())
    panel = tk.Frame(win, bg="white", padx=px(26), pady=px(22))
    panel.pack(fill="both")
    top = tk.Frame(panel, bg="white")
    top.pack(fill="x")
    label(top, _ISSUER, 10, _ACCENT, True).pack(side="left")
    timer = label(top, "", 9, _MUTED)
    timer.pack(side="right", padx=(px(32), 0))
    heading = label(panel, "Thiết lập OTP", 18, bold=True)
    heading.pack(anchor="w", pady=(px(12), px(2)))
    short = name if len(name) <= 49 else name[:23] + "…" + name[-23:]
    label(panel, "Dự án · " + short, color=_MUTED, wraplength=px(395)).pack(anchor="w")
    body = tk.Frame(panel, bg="white")
    body.pack(fill="x", pady=px(19))
    tk.Frame(panel, bg="#e7e9f2", height=1).pack(fill="x", pady=(0, px(15)))
    buttons = tk.Frame(panel, bg="white")
    buttons.pack(fill="x")
    style = dict(font=("Segoe UI", 10, "bold"), relief="flat", borderwidth=0, cursor="hand2",
                 padx=px(17), pady=px(7), highlightthickness=0)
    primary = tk.Button(buttons, text="Tạo mã QR", command=start, bg=_ACCENT, fg="white",
                        activebackground="#3e33a8", activeforeground="white", **style)
    cancel = tk.Button(buttons, text="Hủy", command=close, bg="#eff1f8", fg=_INK, **style)
    feedback = None
    tick()
    if gate.configured():
        configured()
    else:
        intro = label(body, "Chuẩn bị ứng dụng xác thực trên điện thoại. Mã QR sẽ chỉ xuất hiện "
                      "trong cửa sổ này sau khi bạn bấm Tạo mã QR.", 11, wraplength=px(395))
        intro.pack(anchor="w")
        primary.pack(side="right", padx=(px(10), 0))
    cancel.pack(side="right")
    center()
    win.deiconify()
    if ready is not None:
        win.after_idle(ready)
    try:
        win.mainloop()
    finally:
        secret = None
