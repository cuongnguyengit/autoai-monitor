"""On-demand, read-only document preview. Never load links or launch a viewer."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import math
import re
import stat
import threading
from contextlib import closing
from pathlib import Path

from . import chat_files as files
from .conversation import _PEM, _SECRET

_TEXT_LIMIT = 1024 * 1024
_PDF_LIMIT = 32 * _TEXT_LIMIT
_RESPONSE_LIMIT = 6 * _TEXT_LIMIT
_PIXELS = 4_000_000
_PDF_LOCK = threading.Lock()  # PDFium is not thread-safe, including handle destruction.
_MARKDOWN = {".md", ".markdown"}
_INVALID = "Chỉ xem được tệp hợp lệ trong dự án."
_OUTSIDE = "Tệp nằm ngoài các thư mục được phép xem trên máy nguồn."
ROOTS_FILE = Path.home() / ".autoai-monitor" / "document-roots.json"


def _shared(root, relative):
    """Only source-local settings can opt a workspace in to a sibling directory."""
    try:
        info = ROOTS_FILE.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 64 * 1024
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            return False
        settings = json.loads(ROOTS_FILE.read_text(encoding="utf-8-sig"))
        if not isinstance(settings, dict):
            return False
        folders = next((v for k, v in settings.items() if Path(k) == root), None)
        if not isinstance(folders, list):
            return False
        for folder in folders:
            if not isinstance(folder, str) or not folder.startswith("../"):
                continue
            parts = folder[3:].split("/")
            if not all(files._valid_name(p) for p in parts):
                continue
            allowed = Path(*parts)
            if relative != allowed and relative.is_relative_to(allowed):
                return True
    except (OSError, ValueError, RecursionError):
        pass
    return False


class FolderLocked(ValueError):
    def __init__(self, name):
        super().__init__("Cần mở khóa thư mục để xem tệp này.")
        self.name = name
        self.folder = name.rpartition("/")[0]


def _target(root, name, folder=None):
    outside = name.startswith("../")
    tail = name[3:] if outside else name
    parts = tail.split("/")
    ext = Path(tail).suffix.lower()
    doc = ext in files._DOCUMENTS
    if (len(tail) > 1024 or len(parts) > files._MAX_DEPTH or not (doc or ext in files._EXT)
            or not all(files._valid_name(part) for part in parts)):
        raise ValueError(_INVALID)
    blocked = any(files._blocked(p, document=doc) for p in parts[:-1])
    restricted = blocked or (outside and not (doc and _shared(root, Path(tail))))
    if restricted:
        if (len(parts) < 2 or any(files._blocked(p, document=doc, unlocked=True) for p in parts[:-1])):
            raise ValueError(_OUTSIDE)
        if name.rpartition("/")[0] != folder:
            raise FolderLocked(name)
    # Start checks at the common parent so even a junction in the configured
    # directory itself is rejected. Nothing here grants search or prompt access.
    return (root.parent if outside else root), tail, restricted


def _relative(root, path):
    # Lexical comparison first: never resolve, stat or access an outside/UNC path.
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        raise ValueError(_INVALID) from None


def _name(root, value, cwd, base, folder=None):
    if not isinstance(value, str) or not 0 < len(value) <= 4096 or not value.isprintable():
        raise ValueError(_INVALID)
    # The browser has already decoded the link once. No URL decoding on the source.
    value = value.replace("\\", "/")
    if value.lower().startswith("file:///"):
        value = value[7:]
    if re.match(r"^/[a-zA-Z]:/", value):
        value = value[1:]
    if "//" in value or "%" in value or value.endswith("/"):
        raise ValueError(_INVALID)
    if value.startswith("/") or re.match(r"^[a-zA-Z]:/", value):
        if any(part in (".", "..") for part in value.split("/")):
            raise ValueError(_INVALID)
        path = Path(value)
        if path.is_relative_to(root):
            return _relative(root, path)
        return "../" + _relative(root.parent, path)

    if base is not None:
        if not isinstance(base, str) or Path(base).suffix.lower() not in _MARKDOWN:
            raise ValueError(_INVALID)
        # Validate the already displayed Markdown location without reading its body.
        base_root, base_name, locked = _target(root, base, folder)
        files._checked(base_root, base_name, document=True, unlocked=locked)
        prefix = base.split("/")[:-1]
    elif cwd is not None:
        prefix = list(Path(_relative(root, Path(cwd))).parts)
    else:
        prefix = []
    parts = value.split("/")
    explicit = parts[0] in (".", "..")
    while parts and parts[0] in (".", ".."):
        if parts.pop(0) == "..":
            if prefix == [".."]:
                raise ValueError(_OUTSIDE)
            if prefix:
                prefix.pop()
            else:
                prefix.append("..")
    if not parts or any(part in ("", ".", "..") for part in parts):
        raise ValueError(_INVALID)
    name = "/".join(prefix + parts)
    # A copied viewer path can also start with "../" for an approved sibling.
    # Prefer an existing cwd-local file and never retry a blocked path or a
    # Markdown-relative link against a different directory.
    shared_link = value.startswith("../") and not name.startswith("../")
    if base is None and name != value and (not explicit or shared_link):
        try:
            _, _, locked = _target(root, name, folder)
            files._checked(root, name, document=Path(name).suffix.lower() in files._DOCUMENTS, unlocked=locked)
        except FolderLocked:
            return name
        except FileNotFoundError:
            return value  # _target still requires an explicit grant for siblings.
    return name


def challenge(root, path, *, cwd=None, base=None, folder=None):
    """Recompute the scope from the requested link, before consuming a code."""
    try:
        root = files._root(root)
        name = _name(root, path, cwd, base, folder)
        try:
            _target(root, name)
        except FolderLocked as pending:
            return pending
    except (OSError, RuntimeError, UnicodeError):
        raise ValueError(_INVALID) from None
    raise ValueError("Tệp này không cần mở khóa thư mục.")


def _revision(digest, expected):
    if expected is not None and digest != expected:
        raise ValueError("Tệp đã thay đổi. Hãy mở lại để xem phiên bản mới.")
    return digest


class _PdfError(ValueError):
    pass


def _render(data, number, width):
    try:
        import pypdfium2 as pdfium
        import PIL.Image  # noqa: F401 - check the optional backend before rendering
    except ImportError:
        raise ValueError("Máy nguồn chưa có thư viện xem PDF.") from None
    try:
        if not data.startswith(b"%PDF-"):
            raise _PdfError("Tệp không phải PDF hợp lệ.")
        with closing(pdfium.PdfDocument(data)) as pdf:
            pages = len(pdf)
            if number > pages:
                raise _PdfError("Trang PDF không tồn tại.")
            with closing(pdf[number-1]) as page:
                w, h = page.get_size()
                if not (0 < w <= 200_000 and 0 < h <= 200_000):
                    raise _PdfError("Kích thước trang PDF không hợp lệ.")
                with closing(page.get_textpage()) as layer:
                    if not 0 <= layer.count_chars() <= _TEXT_LIMIT:
                        raise _PdfError("Trang PDF có quá nhiều nội dung.")
                    text = layer.get_text_range()
                    if _PEM.search(text) or _SECRET.search(text):
                        raise _PdfError("Trang PDF có thông tin nhạy cảm.")
                # Bound both dimensions and surface area before allocating a bitmap.
                scale = math.nextafter(min(width / w, min(4096, _PIXELS // width) / h), 0.0)
                if math.ceil(w * scale) * math.ceil(h * scale) > _PIXELS:
                    raise _PdfError("Trang PDF vượt quá giới hạn hiển thị.")
                with closing(page.render(scale=scale, may_draw_forms=False, draw_annots=False)) as bitmap:
                    with bitmap.to_pil() as image, io.BytesIO() as buf:
                        image.save(buf, format="JPEG", quality=86)
                        if buf.tell() > (_RESPONSE_LIMIT - 8192) * 3 // 4:
                            raise _PdfError("Trang PDF quá lớn. Hãy thử độ phân giải thấp hơn.")
                        encoded = base64.b64encode(buf.getvalue()).decode("ascii")
            return pages, "data:image/jpeg;base64," + encoded
    except _PdfError:
        raise
    except Exception:
        raise ValueError("Không đọc được PDF. Tệp có thể đã hỏng hoặc được bảo vệ.") from None


def document(root, path, *, cwd=None, base=None, page=1, width=1200, revision=None, folder=None):
    if type(page) is not int or page < 1 or type(width) is not int or not 1 <= width <= 2400:
        raise ValueError("Số trang hoặc độ phân giải không hợp lệ.")
    try:
        root = files._root(root)
        name = _name(root, path, cwd, base, folder)
        read_root, read_name, locked = _target(root, name, folder)
        scope = {"folder": folder} if locked else {}
        ext = Path(name).suffix.lower()
        if ext == ".pdf":
            with _PDF_LOCK:
                data = files._read_bytes(read_root, read_name, _PDF_LIMIT, document=True, unlocked=locked)
                digest = _revision(hashlib.sha256(data).hexdigest(), revision)
                pages, image = _render(data, page, width)
                return dict(path=name, kind="pdf", bytes=len(data), page=page, pages=pages, image=image,
                            revision=digest, attachable=False, **scope)
        if page != 1:
            raise ValueError("Tài liệu văn bản chỉ có một trang.")
        doc = ext in files._DOCUMENTS
        data = files._read_bytes(read_root, read_name, _TEXT_LIMIT if doc else files._LIMIT,
                                 document=doc, unlocked=locked)
        text = files._text(data)
        digest = _revision(hashlib.sha256(text.encode()).hexdigest(), revision)
        attachable = False
        if not locked and read_root == root and len(data) <= files._LIMIT:
            try:
                files._checked(root, name)  # Same text and size, original picker path policy.
                attachable = True
            except (OSError, RuntimeError, ValueError):
                pass
        result = dict(path=name, kind="markdown" if ext in _MARKDOWN else "html" if doc else "code", bytes=len(data),
                      page=1, pages=1, text=text, revision=digest, attachable=attachable, **scope)
        if len(json.dumps(result, ensure_ascii=False).encode()) > _RESPONSE_LIMIT:
            raise ValueError("Tài liệu vượt quá giới hạn hiển thị.")
        return result
    except (OSError, RuntimeError, UnicodeError, OverflowError):
        raise ValueError(_INVALID) from None
