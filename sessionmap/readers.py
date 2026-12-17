"""Optional image and document readers, installed only by explicit request."""
from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import sysconfig
import tempfile
from importlib.resources import files
from pathlib import Path


def _settings():
    data = files("sessionmap").joinpath("requirements-uploads.txt").read_bytes().replace(b"\r\n", b"\n")
    key = hashlib.sha256(data).hexdigest()[:16]
    path = Path.home() / ".autoai-monitor" / "readers" / (
        f"{sys.implementation.cache_tag}-{sysconfig.get_platform()}-{key}")
    return path, data


def enable():
    folder, _ = _settings()
    if (folder / ".installed").is_file() and str(folder) not in sys.path:
        sys.path.insert(1, str(folder))


def setup():
    target, requirements = _settings()
    if not (target / ".installed").is_file():
        if target.exists():
            raise RuntimeError(f"Thư mục cài bộ đọc chưa hoàn tất. Kiểm tra {target}")
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
            staging = Path(tmp) / "lib"
            pins = Path(tmp) / "requirements.txt"
            pins.write_bytes(requirements)
            print("Đang cài bộ đọc tệp cho tài khoản hiện tại…", flush=True)
            try:
                subprocess.run([sys.executable, "-I", "-m", "pip", "install", "--no-input",
                                "--disable-pip-version-check", "--only-binary=:all:", "--no-compile",
                                "--target", str(staging), "-r", str(pins)], check=True, cwd=tmp)
                subprocess.run([sys.executable, "-I", "-S", "-B", "-c",
                                "import sys;sys.path.insert(0,sys.argv[1]);"
                                "import PIL.Image,pillow_heif,pypdfium2,defusedxml,olefile,xlrd",
                                str(staging)], check=True, cwd=tmp)
            except subprocess.CalledProcessError:
                raise RuntimeError("Chưa cài được bộ đọc. Kiểm tra pip, kết nối mạng và phiên bản Python.") from None
            (staging / ".installed").write_text("ok\n", encoding="ascii")
            try:
                os.rename(staging, target)
            except OSError:
                if not (target / ".installed").is_file():
                    raise
    print("Bộ đọc tệp đã sẵn sàng.", target)
