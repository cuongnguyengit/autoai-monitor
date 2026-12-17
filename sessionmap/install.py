"""Install only the local zipapp and its Windows launcher in an existing project."""
from __future__ import annotations

import io
import stat
import tempfile
import zipfile
from pathlib import Path


_MARKER = b"autoai-monitor-local-v1\n"
_LAUNCHER = (
    b"@echo off\r\n"
    b"setlocal DisableDelayedExpansion\r\n"
    b'python "%~dp0tools\\autoai-monitor.pyz" --root "%~dp0." --open\r\n'
    b"if errorlevel 1 pause\r\n"
)


def _existing(path: Path, *, directory=False):
    try:
        entry = path.lstat()
    except FileNotFoundError:
        return False
    redirected = stat.S_ISLNK(entry.st_mode) or (
        getattr(entry, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    valid = stat.S_ISDIR(entry.st_mode) if directory else stat.S_ISREG(entry.st_mode) and entry.st_nlink == 1
    if redirected or not valid:
        raise ValueError(f"{path} bị chuyển hướng hoặc không đúng loại.")
    return True


def _check_package(source):
    try:
        with zipfile.ZipFile(source) as package:
            member = package.getinfo("AUTOAI-MONITOR")
            if member.file_size == len(_MARKER) and package.read(member) == _MARKER:
                return
    except (zipfile.BadZipFile, KeyError, RuntimeError):
        pass
    raise ValueError("Tệp không phải gói AutoAI Monitor local.")


def install(source: Path, root: Path):
    root = root.absolute()
    for folder in (*reversed(root.parents), root):
        if not _existing(folder, directory=True):
            raise ValueError(f"Thư mục dự án {root} không tồn tại.")
    tools = root / "tools"
    target, launcher = tools / "autoai-monitor.pyz", root / "Open-AutoAI-Monitor.cmd"
    data = source.read_bytes()
    _check_package(io.BytesIO(data))
    _existing(tools, directory=True)
    has_launcher, upgrading = _existing(launcher), _existing(target)
    if has_launcher and (launcher.stat().st_size != len(_LAUNCHER) or launcher.read_bytes() != _LAUNCHER):
        raise ValueError(f"Không ghi đè tệp lệnh có sẵn {launcher}.")
    if upgrading:
        _check_package(target)

    tools.mkdir(exist_ok=True)
    if not upgrading:
        with target.open("xb") as output:
            output.write(data)
    elif target.read_bytes() != data:
        output = tempfile.NamedTemporaryFile(dir=tools, delete=False)
        staging = Path(output.name)
        try:
            with output:
                output.write(data)
            staging.replace(target)
        finally:
            staging.unlink(missing_ok=True)
    if not has_launcher:
        with launcher.open("xb") as output:
            output.write(_LAUNCHER)
