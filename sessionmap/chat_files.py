"""Bounded source file picker. Search exposes names only, selection rechecks each file."""
from __future__ import annotations

import hashlib
import os
import re
import stat
import unicodedata
from collections import deque
from itertools import islice
from pathlib import Path

from .conversation import _PEM, _SECRET

_LIMIT = 48 * 1024
_MAX_ENTRIES = 12_000
_MAX_DEPTH = 12
_INVALID = "Chỉ chọn tệp mã nguồn hoặc tài liệu hợp lệ trong dự án."
_TOO_LARGE = "Tổng dung lượng tệp đính kèm không được vượt quá 48 KiB."
_EXT = set("""
    .py .pyi .js .jsx .mjs .cjs .ts .tsx .mts .cts .vue .svelte .html .htm .css .scss .sass .less
    .rs .go .c .h .cpp .hpp .cc .cs .java .kt .swift .dart .rb .php .lua .scala .ex .exs
    .ps1 .psm1 .sh .bash .zsh .bat .cmd .md .mdx .rst
""".split())
_DOCUMENTS = {".md", ".markdown", ".html", ".htm", ".pdf"}
_GENERATED = frozenset("artifacts build builds dist out output outputs temp tmp generated releases exports coverage".split())
_SKIP = set("""
    node_modules bower_components vendor packages-cache site-packages venv virtualenv env
    target dist build builds out output outputs obj bin coverage generated artifacts releases
    tmp temp cache caches __pycache__ runtime log logs runs traces sessions transcripts history
    data datasets dataset testdata fixtures backups backup archive _archive snapshots storage
    db databases database dumps uploads downloads exports captures recordings evidence
""".split())
_PRIVATE = re.compile(
    r"(?:^|[-_. ])(?:env|secrets?|credentials?|passwords?|tokens?|keys?|config(?:s|uration)?|"
    r"settings|private|cookies?|certs?|keystore|auth|oauth|apikey|passwd|id_rsa|id_ed25519)(?:[-_. ]|$)", re.I)
_DEVICE = re.compile(r"(?:con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\s*\.|$)", re.I)
_FLAGS = stat.FILE_ATTRIBUTE_REPARSE_POINT | stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM


def _valid_name(part):
    if (not re.fullmatch(r"[\w()\[\]+-][\w. ()\[\]+-]*", part) or part.endswith((" ", "."))
            or unicodedata.normalize("NFKC", part) != part or _DEVICE.match(part)):
        return False
    words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "-", part)
    return not _PRIVATE.search(words)


def _blocked(part, *, document=False, unlocked=False):
    name = part.casefold()
    if document and name in ("output", "outputs"):
        return False
    skip = _SKIP - _GENERATED if unlocked else _SKIP
    return name in skip or not skip.isdisjoint(re.split(r"[-_. ]", name))


def _allowed(part, info, directory, *, document=False, unlocked=False):
    if getattr(info, "st_file_attributes", 0) & _FLAGS:
        return False
    if directory:
        return stat.S_ISDIR(info.st_mode) and not _blocked(part, document=document, unlocked=unlocked)
    extensions = _DOCUMENTS if document else _EXT
    return (stat.S_ISREG(info.st_mode) and info.st_nlink <= 1 and Path(part).suffix.lower() in extensions
            and not re.search(r"(?:^|[._-])(?:log|dump|backup|min|generated)\.", part, re.I))


def _root(root):
    try:
        root = Path(root).absolute()
        info = root.lstat()
        if stat.S_ISDIR(info.st_mode) and not getattr(info, "st_file_attributes", 0) & _FLAGS:
            return root.resolve(strict=True)
    except (OSError, RuntimeError, TypeError, ValueError):
        pass
    raise ValueError(_INVALID)


def search(root: Path, query: str) -> list[str]:
    if not isinstance(query, str) or len(query) > 128 or (query and not query.isprintable()):
        raise ValueError("Từ khóa tìm tệp không hợp lệ.")
    root, query = _root(root), query.strip().casefold()
    queue, matches = deque([(root, 0)]), []
    remaining = _MAX_ENTRIES
    while queue and remaining:
        folder, depth = queue.popleft()
        try:
            if folder.resolve(strict=True) != folder:
                continue
            with os.scandir(folder) as entries:
                for entry in islice(entries, remaining):
                    remaining -= 1
                    if not _valid_name(entry.name):
                        continue
                    path = folder / entry.name
                    info = entry.stat(follow_symlinks=False)
                    if stat.S_ISDIR(info.st_mode):
                        if depth + 1 < _MAX_DEPTH and _allowed(entry.name, info, True):
                            queue.append((path, depth + 1))
                    elif info.st_size <= _LIMIT and _allowed(entry.name, info, False):
                        name = path.relative_to(root).as_posix()
                        if len(name) <= 1024 and query in name.casefold():
                            matches.append(name)
        except (OSError, RuntimeError):
            continue
    matches.sort(key=lambda s: (not Path(s).name.casefold().startswith(query), s.count("/"), s.casefold()))
    # Windows DirEntry.stat() omits the hard-link count. Recheck the shortlist.
    result = []
    for name in matches:
        try:
            if (root / name).lstat().st_nlink == 1:
                result.append(name)
                if len(result) == 30:
                    break
        except OSError:
            continue
    return result


def _checked(root, name, *, document=False, unlocked=False):
    parts = name.split("/")
    if len(parts) > _MAX_DEPTH or len(name) > 1024:
        raise ValueError(_INVALID)
    path = root
    for i, part in enumerate(parts):
        if not _valid_name(part):
            raise ValueError(_INVALID)
        path = path / part
        info = path.lstat()
        if not _allowed(part, info, i < len(parts) - 1, document=document, unlocked=unlocked):
            raise ValueError(_INVALID)
    if path.resolve(strict=True) != path:
        raise ValueError(_INVALID)
    return path, info


def _read_bytes(root, name, remaining, *, document=False, unlocked=False):
    path, info = _checked(root, name, document=document, unlocked=unlocked)
    too_large = (f"Tài liệu vượt quá giới hạn {remaining // (1024 * 1024)} MiB." if document else _TOO_LARGE)
    if info.st_size > remaining:
        raise ValueError(too_large)
    with path.open("rb") as stream:
        current = os.fstat(stream.fileno())
        if not os.path.samestat(info, current) or current.st_nlink > 1 or path.resolve(strict=True) != path:
            raise ValueError(_INVALID)
        data = stream.read(remaining + 1)
    if len(data) > remaining:
        raise ValueError(too_large)
    return data


def _text(data):
    text = data.decode("utf-8-sig")
    if re.search(r"[\x00-\x08\x0b\x0e-\x1f\x7f]", text) or _PEM.search(text) or _SECRET.search(text):
        raise ValueError("Tệp có dữ liệu nhị phân hoặc thông tin nhạy cảm.")
    return text


def preview(root: Path, name: str, *, with_size=False) -> dict:
    """Read a user-selected file only, with the same restrictions as sending it."""
    if not isinstance(name, str):
        raise ValueError(_INVALID)
    try:
        data = _read_bytes(_root(root), name, _LIMIT)
        text = _text(data)
    except (OSError, RuntimeError, UnicodeError):
        raise ValueError(_INVALID) from None
    result = {"path": name, "text": text, "revision": hashlib.sha256(text.encode()).hexdigest()}
    if with_size:
        result["bytes"] = len(data)
    return result


def context(root: Path, paths: list[str | dict]) -> str:
    if not isinstance(paths, list) or len(paths) > 4:
        raise ValueError("Chọn tối đa 4 tệp khác nhau.")
    names = [p.get("path") if isinstance(p, dict) else p for p in paths]
    if (any(not isinstance(p, str) for p in names)
            or len({p.casefold() for p in names}) != len(names)):
        raise ValueError("Chọn tối đa 4 tệp khác nhau.")
    if not paths:
        return ""
    root, result, remaining = _root(root), [], _LIMIT
    for name, selection in zip(names, paths):
        file = preview(root, name)
        text = file["text"]
        if isinstance(selection, dict):
            if selection.get("revision") != file["revision"]:
                raise ValueError("File đã thay đổi. Mở lại file và chọn lại đoạn code trước khi gửi.")
            start, end = selection.get("start"), selection.get("end")
            lines = text.split("\n")
            if type(start) is not int or type(end) is not int or not 1 <= start <= end <= len(lines):
                raise ValueError("Khoảng dòng không hợp lệ.")
            text = "\n".join(lines[start-1:end])
            name += f" (dòng {start}–{end})"
        fence = "`" * max(3, 1 + max(map(len, re.findall(r"`+", text)), default=0))
        snippet = f"\n\nTệp {name}\n{fence}\n{text}\n{fence}"
        remaining -= len(snippet.encode("utf-8"))
        if remaining < 0:
            raise ValueError(_TOO_LARGE)
        result.append(snippet)
    return "".join(result)
