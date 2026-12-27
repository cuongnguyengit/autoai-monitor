"""Per-user, per-workspace Chat defaults. Only the local launcher writes them."""
from __future__ import annotations

import hashlib
import json
import os
import stat
import tempfile
from pathlib import Path

from .full_access import _Grant


def _policy_file(root):
    key = os.path.normcase(str(Path(root).resolve()))
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
    return Path.home() / ".autoai-monitor" / "chat-permissions" / (digest + ".json"), digest


def _private(path, *, directory):
    info = path.lstat()
    if not (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)):
        return False
    if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        return False
    if not directory and (info.st_nlink != 1 or info.st_size > 512):
        return False
    return os.name == "nt" or (info.st_uid == os.geteuid() and not info.st_mode & 0o022)


def full_default(root):
    """Untrusted, missing or malformed files never enable full access."""
    try:
        path, digest = _policy_file(root)
        if (not _private(path.parent.parent, directory=True) or not _private(path.parent, directory=True)
                or not _private(path, directory=False)):
            return False
        return json.loads(path.read_bytes()) == {"workspace": digest, "permission": "full"}
    except (OSError, ValueError, RuntimeError):
        return False


def set_default(root, permission):
    if permission not in ("read", "full"):
        raise ValueError("Quyền mặc định không hợp lệ.")
    path, digest = _policy_file(root)
    for directory in (path.parent.parent, path.parent):
        directory.mkdir(mode=0o700, exist_ok=True)
        if not _private(directory, directory=True):
            raise ValueError("Hãy kiểm tra quyền ghi của thư mục cấu hình Monitor trong hồ sơ cá nhân.")
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as out:
        tmp = Path(out.name)
        json.dump({"workspace": digest, "permission": permission}, out)
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    if full_default(root) != (permission == "full"):
        raise ValueError("Không xác nhận được quyền đã lưu cho dự án.")


def workspace_grant(root, provider, cwd, session):
    """Called only for an explicit full turn on an opted-in source process."""
    cwd = Path(cwd).resolve()
    if provider not in ("codex", "claude") or not cwd.is_relative_to(Path(root).resolve()) or not cwd.is_dir():
        raise ValueError("Phạm vi phiên không hợp lệ.")
    return _Grant(provider, cwd, session)
