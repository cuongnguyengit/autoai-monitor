"""Project-local Open Artifacts library. Only a Page's index.html is writable."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import threading
import time

from .artifact_setup import command, installed, port_for

PREFIX = "open-artifacts://artifact/"
IDENTIFIER = re.compile(r"art_[a-zA-Z0-9_-]{8,80}")
MAX_PAGE = 1024 * 1024
CONFLICT = "Bản trên máy đã thay đổi. Bản nháp của bạn vẫn còn. Hãy xem bản mới trước khi lưu."
UNAVAILABLE = "Chưa kết nối được Open Artifacts trên máy này. Hãy thử lại."
_cache = {}
_lock = threading.Lock()


class LibraryError(ValueError):
    pass


def _call(root, request):
    # Use the same project launcher as both CLI agents. Document contents go
    # through stdin, never in the OS process arguments or in an error reply.
    proc = subprocess.run([*command(root)[:3], "monitor-stdin"], cwd=root, timeout=15,
                          input=json.dumps(request, ensure_ascii=False).encode("utf-8"),
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, shell=False,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    data = json.loads(proc.stdout)
    if isinstance(data, dict) and isinstance(data.get("error"), dict) and data["error"].get("code") == "conflict":
        raise LibraryError(CONFLICT)
    if proc.returncode or not isinstance(data, dict) or "error" in data:
        raise LibraryError(UNAVAILABLE)
    return data


def _folder(root, folder):
    base = folder.parent
    if base not in (root / "artifacts", root / "outputs" / "agent-artifacts") or folder.name in ("", ".", ".."):
        return False
    # Reject junctions, symlinks and any redirected ancestor of this artifact.
    for path in (base.parent, base, folder):
        info = path.lstat()
        if (not stat.S_ISDIR(info.st_mode)
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                or path.resolve(strict=True) != path):
            return False
    return True


def _list(root):
    query = {"action": "list", "limit": 200}
    library = {}
    address = f"http://127.0.0.1:{port_for(root)}/a/"
    for _ in range(20):
        data = _call(root, query)
        for row in data["artifacts"]:
            if not isinstance(row, dict) or not isinstance(row.get("root"), str):
                continue
            url = row.get("url")
            if not isinstance(url, str) or not url.startswith(PREFIX):
                continue
            ident = url.removeprefix(PREFIX)
            folder = Path(row["root"])
            try:
                if not IDENTIFIER.fullmatch(ident) or not _folder(root, folder):
                    continue
            except (OSError, ValueError, RuntimeError):
                continue
            meta = dict(id=ident, title=str(row.get("title") or "Artifact")[:180],
                        type=str(row.get("type", ""))[:50], updated=str(row.get("updatedAt", ""))[:40],
                        url=address + ident)
            library[ident] = meta, folder
        cursor = data.get("next_cursor")
        if not cursor:
            break
        query["cursor"] = cursor
    # One short-lived snapshot for the current Monitor. Never look up another
    # project's IDs, even when two project libraries contain the same ID.
    with _lock:
        _cache.clear()
        _cache[root] = time.monotonic(), library
    return library


def _lookup(root, ident, refresh):
    if not isinstance(ident, str) or not IDENTIFIER.fullmatch(ident):
        raise LibraryError("Mã artifact không hợp lệ.")
    with _lock:
        at, library = _cache.get(root, (0, {}))
    if refresh or ident not in library or time.monotonic() - at > 30:
        library = _list(root)
    row = library.get(ident)
    if not row or not _folder(root, row[1]):
        raise LibraryError("Artifact này không còn trong thư viện của dự án.")
    return row


def _page(folder):
    path = folder / "index.html"
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or path.resolve(strict=True) != path):
        raise LibraryError("Trang chưa có nội dung hợp lệ. Hãy mở lại khi Agent viết xong.")
    with path.open("rb") as f:
        if not os.path.samestat(info, os.fstat(f.fileno())):
            raise LibraryError(CONFLICT)
        raw = f.read(MAX_PAGE + 1)
    if len(raw) > MAX_PAGE:
        raise LibraryError("Trang trên 1 MiB. Hãy dùng trình chỉnh sửa Open Artifacts đầy đủ.")
    return raw.decode("utf-8"), hashlib.sha256(raw).hexdigest()


def _doc(root, meta, selected, revision):
    # The built-in Docs action renders its own tree. Never access CRDT files.
    query = {"action": "call", "url": PREFIX + meta["id"], "name": "read", "args": {}}
    files = _call(root, query)["files"]
    tabs = [{"id": row["id"], "name": row["name"][:140]} for row in files
            if isinstance(row, dict) and isinstance(row.get("id"), str) and isinstance(row.get("name"), str)]
    if not tabs:
        raise LibraryError("Tài liệu chưa có nội dung. Hãy thử lại sau.")
    tab = selected if selected is not None else tabs[0]["id"]
    if not any(t["id"] == tab for t in tabs):
        raise LibraryError("Không tìm thấy trang này trong tài liệu.")
    current = next(row for row in files if isinstance(row, dict) and row.get("id") == tab)
    if current.get("rev") is not None and current["rev"] == revision:
        return {"unchanged": True, "revision": revision}
    call = {"ref": {"object": "node", "id": tab}, "payload": {"kind": "markdown"}}
    page = _call(root, dict(query, args={"call": call}))
    if not isinstance(page.get("markdown"), str) or len(page["markdown"].encode()) > MAX_PAGE:
        raise LibraryError("Hãy mở tài liệu này trong Open Artifacts đầy đủ.")
    return {"item": meta, "tabs": tabs, "tab": tab, "markdown": page["markdown"], "revision": page.get("rev")}


def _dispatch(root, req):
    action = req["action"]
    if action == "artifacts":
        return {"items": [item for item, _ in _list(root).values()],
                "baseUrl": f"http://127.0.0.1:{port_for(root)}/"}
    if action not in ("artifactRead", "artifactSave"):
        raise LibraryError("Thao tác không được hỗ trợ.")
    save = action == "artifactSave"
    meta, folder = _lookup(root, req.get("id"), save)
    if meta["type"] != "page":
        if save:
            raise LibraryError("Hãy sửa loại artifact này bằng trình chỉnh sửa Open Artifacts đầy đủ.")
        if meta["type"] == "docs":
            return _doc(root, meta, req.get("tab"), req.get("revision"))
        return {"item": meta}
    content, revision = _page(folder)
    if not save:
        if req.get("revision") == revision:
            return {"unchanged": True, "revision": revision}
        return {"item": meta, "content": content, "revision": revision}
    if req.get("revision") != revision:
        raise LibraryError(CONFLICT)
    new = req.get("content")
    if not isinstance(new, str) or not new.strip() or "\0" in new or len(new.encode("utf-8")) > MAX_PAGE:
        raise LibraryError("Cần một trang HTML có nội dung và tối đa 1 MiB.")
    if new != content:
        # Only the daemon can compare and write atomically after our local read.
        result = _call(root, {"action": "publish", "url": PREFIX + meta["id"], "files": {"index.html": new},
                              "if_match": {"index.html": revision}})
        expected = hashlib.sha256(new.encode("utf-8")).hexdigest()
        if not any(isinstance(row, dict) and row.get("path") == "index.html" and row.get("sha256") == expected
                   for row in result.get("written", [])):
            raise LibraryError("Chưa xác nhận được bản đã lưu. Hãy kiểm tra bản trên máy.")
        revision = expected
    return {"revision": revision}


def dispatch(root: Path, req: dict) -> dict:
    try:
        root = root.resolve(strict=True)
        if not installed(root):
            raise LibraryError("Open Artifacts chưa được cài cho dự án này.")
        return _dispatch(root, req)
    except LibraryError as exc:
        return {"error": str(exc), "conflict": str(exc) == CONFLICT}
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, subprocess.SubprocessError):
        return {"error": UNAVAILABLE}
