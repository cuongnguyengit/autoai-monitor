"""Start the local AutoAI Monitor from a project directory."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

if sys.version_info < (3, 11):
    sys.exit("AutoAI Monitor requires Python 3.11 or newer.")

# Both launchers use isolated mode. Only the installed package is needed.
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

from sessionmap import __version__
from sessionmap.dashboard import add_local_options, print_stats, serve
from sessionmap.store import Store


def main():
    parser = argparse.ArgumentParser(
        prog="autoai-monitor", allow_abbrev=False,
        description="Xem token, thời gian và bản đồ phiên Codex, Claude Code của thư mục hiện tại.",
        epilog="Chỉ nghe trên 127.0.0.1. Nhấn Ctrl+C để dừng.")
    parser.add_argument("--version", action="version", version=f"AutoAI Monitor {__version__}")
    add_local_options(parser)
    args = parser.parse_args()
    try:
        root = (args.root or Path.cwd()).expanduser().resolve()
        if not root.is_dir():
            parser.error(f"Không tìm thấy thư mục project: {root}")
        store = Store(root, args.codex_home.expanduser().resolve(), args.claude_home.expanduser().resolve())
        info = store.overview()
        if args.check:
            return print_stats(store, info)
        print("Workspace:", root)
        serve(store, args.port, args.open)
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
