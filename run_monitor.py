"""Start the local AutoAI Monitor from a project directory."""
from __future__ import annotations

import argparse
import os
import sys
import zipfile
from pathlib import Path

if sys.version_info < (3, 11):
    sys.exit("AutoAI Monitor requires Python 3.11 or newer.")

for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8")

# Both launchers use isolated mode. Only the installed package is needed.
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

from sessionmap import __version__  # noqa: E402
from sessionmap.dashboard import add_local_options, print_stats, serve  # noqa: E402
from sessionmap.store import Store  # noqa: E402


def main():
    parser = argparse.ArgumentParser(
        prog="autoai-monitor", allow_abbrev=False,
        description="Xem token, thời gian và bản đồ phiên Codex, Claude Code của thư mục hiện tại.",
        epilog="Chỉ nghe trên 127.0.0.1. Nhấn Ctrl+C để dừng.")
    parser.add_argument("--version", action="version", version=f"AutoAI Monitor {__version__}")
    parser.add_argument("--default-permission", choices=("read", "full"),
                        help="Lưu quyền mặc định cho Chat của dự án này. full cho phép chạy lệnh và sửa tệp không cần OTP.")
    parser.add_argument("--chat", action="store_true", help="Bật Chat với các CLI đã cài trên máy.")
    parser.add_argument("--setup", action="store_true",
                        help="Cài bộ đọc tệp và Open Artifacts, thêm skill và MCP cho Codex và Claude trong dự án.")
    parser.add_argument("--setup-artifacts", action="store_true",
                        help="Cài Open Artifacts và tích hợp cả hai CLI cho dự án hiện tại.")
    parser.add_argument("--setup-otp", action="store_true",
                        help="Thiết lập OTP trên Windows hoặc Linux. Linux không có giao diện dùng terminal riêng.")
    parser.add_argument("--setup-uploads", action="store_true",
                        help="Cài bộ đọc ảnh, PDF và Office riêng cho người dùng hiện tại.")
    parser.add_argument("--claude-terminal", action="store_true", help="Dùng CC Auto cho Claude trên Windows.")
    parser.add_argument("--install", type=Path, metavar="DIR", help="Cài gói .pyz vào một project.")
    add_local_options(parser)
    args = parser.parse_args()
    try:
        if args.install is not None:
            from sessionmap.install import install
            if not zipfile.is_zipfile(sys.argv[0]) or not (
                    len(sys.argv) == 3 and sys.argv[1] == "--install"
                    or len(sys.argv) == 2 and sys.argv[1].startswith("--install=")):
                parser.error("Chỉ dùng --install DIR riêng với gói autoai-monitor.pyz.")
            install(Path(sys.argv[0]), args.install.expanduser().absolute())
            print("Đã cài Monitor. Mở Open-AutoAI-Monitor.cmd hoặc chạy python tools/autoai-monitor.pyz")
            return
        if args.claude_terminal and (not args.chat or os.name != "nt"):
            parser.error("--claude-terminal cần --chat trên Windows.")
        root = (args.root or Path.cwd()).expanduser().resolve()
        if not root.is_dir():
            parser.error(f"Không tìm thấy thư mục project: {root}")
        if args.default_permission is not None:
            from sessionmap.chat_policy import set_default
            if args.check or args.setup_otp:
                parser.error("Đặt quyền mặc định riêng hoặc cùng --chat.")
            try:
                set_default(root, args.default_permission)
            except (OSError, ValueError) as error:
                parser.error(str(error))
            print("Đã lưu quyền mặc định cho dự án", root)
            if not args.chat:
                print("Khởi động lại Chat để áp dụng.")
                return
        if args.setup_otp:
            from sessionmap.enrollment import setup_otp
            setup_otp(root)
        if args.setup or args.setup_artifacts:
            from sessionmap.artifact_setup import setup_artifacts
            setup_artifacts(root)
        if args.setup or args.setup_uploads:
            from sessionmap.readers import setup
            setup()
        if args.setup and not args.setup_otp:
            from sessionmap.full_access import otp_supported
            if otp_supported():
                print("OTP · Bấm Thiết lập OTP trong Monitor khi bật Chat, hoặc chạy --setup-otp.")
        if (args.setup or args.setup_otp or args.setup_uploads or args.setup_artifacts) and not args.chat and not args.check:
            return
        if args.chat:
            from sessionmap.readers import enable
            enable()
        store = Store(root, args.codex_home.expanduser().resolve(), args.claude_home.expanduser().resolve())
        info = store.overview(background=not args.check)
        if args.check:
            return print_stats(store, info)
        print("Workspace:", root)
        hub = None
        if args.chat:
            from sessionmap.chat import Chat
            from sessionmap.chat_policy import full_default
            hub = Chat(store, account_launcher=args.claude_terminal, full_access_default=full_default(root))
            if hub.full_access_default:
                print("Chat · Toàn quyền mặc định. Mọi phiên có thể chạy lệnh và thay đổi tệp ngoài dự án mà không cần OTP.")
            print("Chat ·", ", ".join(key for key, path in hub.programs.items() if path) or "Chưa tìm thấy CLI")
        try:
            from sessionmap.enrollment import setup_launcher
            enroll = setup_launcher(root, hub.gate) if hub else None
            serve(store, args.port, args.open, chat=hub.dispatch if hub else None, local_setup=enroll)
        finally:
            if hub:
                hub.close()
    except (OSError, ValueError, RuntimeError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
