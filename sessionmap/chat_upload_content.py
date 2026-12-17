"""Read a single, untrusted upload in the isolated reader. No paths, shell or network."""
from __future__ import annotations

import codecs
from contextlib import closing
import io
import math
from pathlib import PurePosixPath
import re
import stat
import struct
import zipfile

from .chat_files import _EXT, _PRIVATE
from .conversation import _CONTROL, _PEM, _SECRET

_MIB = 1024 * 1024
_TEXT = 64 * 1024
_IMAGE = 3 * _MIB
_FORMATS = {
    ".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".jfif": "JPEG", ".gif": "GIF",
    ".webp": "WEBP", ".heic": "HEIF", ".heif": "HEIF", ".hif": "HEIF", ".avif": "AVIF", ".bmp": "BMP",
    ".tif": "TIFF", ".tiff": "TIFF",
}
_PLAIN = _EXT | set("""
    .txt .text .csv .tsv .json .jsonl .ndjson .jsonc .xml .yaml .yml .toml .ini .properties
    .sql .log .markdown .tex .r .rmd .graphql .proto .diff .patch .dockerfile .ipynb .svg
    .gradle .groovy .m .mm .fs .vb .f90 .pl .jl .clj .hs .sass .styl .srt .vtt
""".split())
_OFFICE = {".docx", ".pptx", ".xlsx"}
SUPPORTED = frozenset(_PLAIN | _OFFICE | set(_FORMATS) | {".doc", ".xls", ".pdf", ".zip"})
_LIMIT = "Đã rút gọn nội dung văn bản ở 64 KiB."
_INVALID = "Tệp hỏng, được mã hóa hoặc không đúng định dạng. Hãy xuất lại tệp rồi thử lại."
_ZIP_LIMIT = "Tệp nén vượt giới hạn an toàn. Hãy tách thành các tệp nhỏ hơn."
_OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


class _Error(ValueError):
    """Only fixed, user-facing messages may cross the reader boundary."""


class _Full(Exception):
    pass


class _Output:
    def __init__(self):
        self.body = io.StringIO()
        self.images = []
        self.notes = []
        self.left = _TEXT + 4096  # Redact whole secrets across XML runs before clipping.

    def note(self, message):
        if message not in self.notes:
            self.notes.append(message)

    def write(self, value):
        raw = value[:self.left+1].encode("utf-8")
        self.body.write(raw[:self.left].decode("utf-8", "ignore"))
        self.left -= len(raw)
        if self.left < 0:
            raise _Full

    def finish(self):
        text = _CONTROL.sub("", self.body.getvalue()).strip("\r\n")
        clean = _SECRET.sub("[redacted]", _PEM.sub("[redacted]", text))
        if clean != text:
            self.note("Đã che chuỗi có dấu hiệu chứa thông tin xác thực.")
        raw = clean.encode("utf-8")
        if len(raw) > _TEXT:
            self.note(_LIMIT)
            clean = raw[:_TEXT].decode("utf-8", "ignore").rstrip()
        if not clean.strip() and not self.images:
            raise _Error("Không tìm thấy nội dung có thể đọc an toàn trong tệp.")
        return clean, tuple(self.images), " ".join(self.notes)


def _decode(data):
    encoding = "utf-8-sig"
    if data.startswith((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE)):
        encoding = "utf-32"
    elif data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        encoding = "utf-16"
    # A partial final character is harmless only if this is a bounded prefix.
    limit = 5 * _TEXT
    try:
        text = codecs.getincrementaldecoder(encoding)().decode(data[:limit], final=len(data) <= limit)
    except UnicodeError:
        raise _Error("Không đọc được mã hóa văn bản. Hãy lưu tệp dưới dạng UTF-8.") from None
    if re.search(r"[\x00-\x08\x0b\x0e-\x1f\x7f]", text):
        raise _Error("Tệp có dữ liệu nhị phân. Hãy kiểm tra lại định dạng.")
    return text


def _encode_image(image):
    from PIL import Image, ImageOps

    if not 0 < image.width * image.height <= 52_000_000 or max(image.size) > 25_000:
        raise _Error("Ảnh vượt giới hạn 52 triệu điểm ảnh hoặc 25.000 px mỗi chiều.")
    image.thumbnail((2048, 2048), Image.Resampling.LANCZOS)
    image = ImageOps.exif_transpose(image)
    if "A" in image.getbands() or "transparency" in image.info:
        rgba = image.convert("RGBA")
        clean = Image.new("RGB", rgba.size, "white")
        clean.paste(rgba, mask=rgba.getchannel("A"))
    else:
        clean = image.convert("RGB")
    clean.info.clear()  # No EXIF, GPS, original filename, profile or comments.
    for quality in (90, 75, 55):
        buffer = io.BytesIO()
        clean.save(buffer, "JPEG", quality=quality)
        if buffer.tell() <= _IMAGE:
            return buffer.getvalue()
    raise _Error("Không thu nhỏ được ảnh xuống 3 MiB. Hãy giảm kích thước ảnh.")


def _image(data, fmt, out):
    from PIL import Image

    if fmt == "HEIF":
        if data.startswith(b"\xff\xd8\xff"):
            # Mobile photo pickers sometimes re-encode a HEIC without changing the filename.
            fmt = "JPEG"
        else:
            from pillow_heif import register_heif_opener
            register_heif_opener(thumbnails=False, depth_images=False, aux_images=False, decode_threads=2)
    with Image.open(io.BytesIO(data), formats=[fmt]) as image:
        if getattr(image, "is_animated", False):
            out.note("Chỉ gửi khung hình đầu hoặc ảnh chính.")
        out.images.append(_encode_image(image))


def _pdf(data, out):
    import pypdfium2 as pdfium
    from .chat_documents import _PDF_LOCK

    if not data.startswith(b"%PDF-"):
        raise _Error(_INVALID)
    with _PDF_LOCK, closing(pdfium.PdfDocument(data)) as doc:
        if len(doc) > 100:
            out.note("Chỉ đọc 100 trang PDF đầu.")
        for i in range(min(len(doc), 100)):
            with closing(doc[i]) as page:
                with closing(page.get_textpage()) as layer:
                    count = layer.count_chars()
                    if count < 0:
                        raise _Error(_INVALID)
                    text = layer.get_text_range(0, min(count, _TEXT + 4097)).strip() if count else ""
                if text:
                    out.write(f"\n[Trang {i+1}]\n{text}\n")
                # An otherwise scanned page sometimes has only a page number in the text layer.
                if text and (len(text) > 40 or not any(page.get_objects(filter=[pdfium.raw.FPDF_PAGEOBJ_IMAGE]))):
                    continue
                if len(out.images) >= 4:
                    out.note("Chỉ gửi ảnh của 4 trang PDF cần xem trực tiếp đầu tiên.")
                    continue
                w, h = page.get_size()
                if not (1 <= w <= 200_000 and 1 <= h <= 200_000):
                    raise _Error("Kích thước trang PDF không hợp lệ.")
                scale = min(2.5, 2048 / max(w, h), math.sqrt(3_500_000 / (w*h)))
                with closing(page.render(scale=scale, may_draw_forms=False)) as bitmap:
                    out.images.append(_encode_image(bitmap.to_pil()))
                out.write(f"\n[Trang {i+1} · ảnh {len(out.images)}]\n")
                out.note("Trang ít chữ được gửi dưới dạng ảnh.")


def _members(z):
    if len(z.filelist) > 2048:
        raise _Error(_ZIP_LIMIT)
    seen, total = set(), 0
    for entry in z.filelist:
        name = entry.orig_filename
        parts = name.removesuffix("/").split("/")
        mode = stat.S_IFMT(entry.external_attr >> 16)
        if (not name.isprintable() or len(name) > 512 or "\\" in name or ":" in name
                or any(part in ("", ".", "..") for part in parts) or len(parts) > 32
                or mode not in (0, stat.S_IFREG, stat.S_IFDIR) or name.casefold() in seen
                or entry.flag_bits & 1 or entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)):
            raise _Error("Tệp nén có mục không an toàn, trùng tên, được mã hóa hoặc dùng kiểu nén không hỗ trợ.")
        seen.add(name.casefold())
        total += entry.file_size
        if (total > 96 * _MIB or entry.file_size > 32 * _MIB
                or entry.file_size > max(_MIB, 300 * entry.compress_size)):
            raise _Error(_ZIP_LIMIT)


def _archive(z, out):
    reads = 0
    for entry in z.filelist:
        if entry.is_dir():
            continue
        name = entry.filename
        parts = name.split("/")
        if (PurePosixPath(name).suffix.lower() not in _PLAIN or any(
                part.startswith(".") or _PRIVATE.search(re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "-", part))
                or part.casefold() in {"node_modules", "__macosx", "venv", "vendor"} for part in parts)):
            out.note("ZIP chỉ đọc tệp văn bản và mã nguồn phù hợp, bỏ qua mục riêng tư hoặc không hỗ trợ.")
            continue
        if reads >= 64:
            out.note("Chỉ đọc tối đa 64 tệp văn bản trong ZIP.")
            break
        reads += 1
        with z.open(entry) as file:
            try:
                text = _decode(file.read(5 * _TEXT + 1))
            except _Error:
                out.note("Đã bỏ qua mục nhị phân hoặc sai mã hóa trong ZIP.")
                continue
        if text.strip():
            out.write(f"\n--- {name} ---\n{text}\n")


def _xml(z, name):
    from defusedxml.ElementTree import iterparse

    depth = 0
    with z.open(name) as file:
        for n, (event, elem) in enumerate(iterparse(file, events=("start", "end"), forbid_dtd=True)):
            start = event == "start"
            depth += 1 if start else -1
            if n > 1_000_000 or depth > 100:
                raise _Error(_ZIP_LIMIT)
            yield start, elem.tag.rsplit("}", 1)[-1], elem
            if not start:
                elem.clear()


def _prose(z, name, out, *, heading=""):
    hidden = False
    for start, tag, node in _xml(z, name):
        if start and tag == "sld" and node.get("show") in ("0", "false"):
            out.note("Đã bỏ qua trang chiếu ẩn.")
            return
        if start and tag == "r":
            hidden = False
        if start and tag == "vanish":
            hidden = True
        if not start:
            if tag == "t" and not hidden and node.text:
                if heading:
                    out.write(heading)
                    heading = ""
                out.write(node.text)
            elif tag in ("p", "br", "cr"):
                out.write("\n")
            elif tag == "tab":
                out.write("\t")


def _parts(z, kind):
    """Follow only the package's own, known sheet or slide parts in display order."""
    base, main, tag, pattern = (("xl", "workbook", "sheet", r"worksheets/sheet[0-9]+\.xml")
                                if kind == ".xlsx" else ("ppt", "presentation", "sldId", r"slides/slide[0-9]+\.xml"))
    files = {}
    for start, key, elem in _xml(z, f"{base}/_rels/{main}.xml.rels"):
        if not start or key != "Relationship" or elem.get("TargetMode") == "External":
            continue
        target = elem.get("Target", "").removeprefix(f"/{base}/")
        if re.fullmatch(pattern, target):
            files[elem.get("Id")] = f"{base}/{target}"
    for start, key, elem in _xml(z, f"{base}/{main}.xml"):
        if start and key == tag and elem.get("state", "visible") == "visible":
            rid = next((v for k, v in elem.attrib.items() if k.endswith("}id")), None)
            if rid and rid in files:
                yield elem.get("name", ""), files.pop(rid)


def _xlsx(z, out):
    strings = []
    if "xl/sharedStrings.xml" in z.namelist():
        for start, tag, elem in _xml(z, "xl/sharedStrings.xml"):
            if start and tag == "si":
                strings.append([])
            elif not start and tag == "t":
                strings[-1].append(elem.text or "")
        strings = ["".join(parts) for parts in strings]
    for title, path in _parts(z, ".xlsx"):
        out.write(f"\n[Trang tính {title}]\n")
        hidden, columns = False, []
        for start, tag, elem in _xml(z, path):
            if start and tag == "col" and elem.get("hidden") in ("1", "true"):
                columns.append((int(elem.get("min")), int(elem.get("max"))))
                if len(columns) > 256:
                    raise _Error(_ZIP_LIMIT)
            elif start and tag == "row":
                hidden = elem.get("hidden") in ("1", "true")
            elif start and tag == "c":
                ref, kind, parts = elem.get("r", ""), elem.get("t"), []
                col = 0
                for char in re.match(r"[A-Z]{0,3}", ref)[0]:
                    col = col*26 + ord(char) - 64
                skip = hidden or (bool(columns) and col == 0) or any(a <= col <= b for a, b in columns)
            elif not start and tag in ("v", "t"):
                parts.append(elem.text or "")
            elif not start and tag == "c" and not skip:
                value = "".join(parts)
                if value and kind == "s":
                    if not value.isdecimal():
                        raise _Error(_INVALID)
                    value = strings[int(value)]
                if value:
                    out.write(f"{ref}={value}\t")
            elif not start and tag == "row":
                out.write("\n")
    out.note("Bảng tính dùng giá trị lưu sẵn, không tính lại công thức.")


def _zip(data, ext, out):
    # Bound central directory allocation before Python builds thousands of ZipInfo objects.
    pos = data.rfind(b"PK\x05\x06", max(0, len(data)-65557))
    if pos < 0 or pos + 22 > len(data):
        raise _Error(_INVALID)
    entries, directory = struct.unpack_from("<HI", data, pos+10)
    if entries > 2048 or directory > _MIB:
        raise _Error(_ZIP_LIMIT)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        _members(z)
        if ext in _OFFICE and any(e.filename.startswith(("word/media/", "ppt/media/", "xl/media/"))
                                  for e in z.filelist):
            out.note("Chỉ đọc văn bản và dữ liệu, bỏ qua ảnh nhúng trong tệp Office.")
        if ext == ".zip":
            _archive(z, out)
        elif ext == ".docx":
            _prose(z, "word/document.xml", out)
        elif ext == ".xlsx":
            _xlsx(z, out)
        else:
            for number, (_, name) in enumerate(_parts(z, ext), 1):
                _prose(z, name, out, heading=f"\n[Trang chiếu {number}]\n")


def _word97(data, out):
    """Read the main story via MS-DOC §2.4.1. Never scan unused sectors or embedded objects."""
    import olefile

    with olefile.OleFileIO(io.BytesIO(data)) as doc:
        word = doc.openstream("WordDocument").read()
        version = struct.unpack_from("<H", word, 2)[0]
        flags = struct.unpack_from("<H", word, 10)[0]
        if word[:2] != b"\xec\xa5" or version < 0xC1 or flags & 0x8100:
            raise _Error("Hãy chuyển tệp Word cũ hoặc được bảo vệ sang DOCX.")
        table = doc.openstream("1Table" if flags & 0x200 else "0Table").read()
    end = struct.unpack_from("<I", word, 0x4C)[0]
    offset, size = struct.unpack_from("<II", word, 0x1A2)
    clx = table[offset:offset+size]
    pos = 0
    while clx[pos] == 1:
        pos += 3 + struct.unpack_from("<H", clx, pos+1)[0]
    length = struct.unpack_from("<I", clx, pos+1)[0]
    pieces = (length-4)//12
    if (clx[pos] != 2 or length != 12*pieces + 4 or not 1 <= pieces <= 100_000
            or pos+5+length > len(clx)):
        raise _Error(_INVALID)
    start = pos+5
    out.note("DOC chỉ trích phần văn bản chính của Word 97–2003.")
    fields = []
    for i in range(pieces):
        a, b = struct.unpack_from("<II", clx, start+4*i)
        if a >= end:
            break
        fc = struct.unpack_from("<I", clx, start+4*(pieces+1)+8*i+2)[0]
        compressed = bool(fc & 0x40000000)
        index = (fc & 0x3fffffff) // (2 if compressed else 1)
        last = index + (min(b, end)-a)*(1 if compressed else 2)
        if b <= a or index < 512 or last > len(word):
            raise _Error(_INVALID)
        raw = word[index:last]
        text = raw.decode("cp1252" if compressed else "utf-16-le", errors="replace")
        # Word fields separate instructions (e.g. a link target) from the displayed result.
        for match in re.finditer(r"[\x13-\x15]|[^\x13-\x15]+", text):
            token = match[0]
            if token == "\x13":
                if len(fields) > 64:
                    raise _Error(_INVALID)
                fields.append(False)
            elif token == "\x14" and fields:
                fields[-1] = True
            elif token == "\x15" and fields:
                fields.pop()
            elif all(fields):
                out.write(token.replace("\r", "\n").replace("\x07", "\t"))


def _xls(data, out):
    import xlrd

    with xlrd.open_workbook(file_contents=data, on_demand=True, ragged_rows=True,
                            formatting_info=True, logfile=io.StringIO()) as book:
        for i in range(book.nsheets):
            sheet = book.sheet_by_index(i)
            if sheet.visibility:
                continue
            out.write(f"\n[Trang tính {sheet.name}]\n")
            for row in range(sheet.nrows):
                if getattr(sheet.rowinfo_map.get(row), "hidden", False):
                    continue
                values = [str(value) if not getattr(sheet.colinfo_map.get(col), "hidden", False) else ""
                          for col, value in enumerate(sheet.row_values(row))]
                if any(values):
                    out.write("\t".join(values) + "\n")
            book.unload_sheet(i)
    out.note("XLS dùng giá trị lưu sẵn, không tính lại công thức.")


def extract(name: str, data: bytes) -> tuple[str, tuple[bytes, ...], str]:
    """Return capped UTF-8 text, at most four metadata-free images, and a short notice."""
    if not isinstance(name, str) or not isinstance(data, bytes) or not data:
        raise _Error("Tệp trống hoặc không hợp lệ.")
    if len(data) > 25 * _MIB:
        raise _Error("Mỗi tệp tải lên được phép tối đa 25 MiB.")
    ext = PurePosixPath(name).suffix.lower()
    if ext not in SUPPORTED:
        raise _Error("Chưa hỗ trợ định dạng tệp này.")
    out = _Output()
    try:
        if ext in _PLAIN:
            out.write(_decode(data))
        elif ext in _FORMATS:
            _image(data, _FORMATS[ext], out)
        elif ext == ".pdf":
            _pdf(data, out)
        elif ext in _OFFICE or ext == ".zip":
            _zip(data, ext, out)
        elif data.startswith(_OLE):
            (_xls if ext == ".xls" else _word97)(data, out)
        else:
            raise _Error(_INVALID)
    except _Full:
        out.note(_LIMIT)
    except _Error:
        raise
    except ImportError:
        raise _Error("Máy chưa có bộ đọc định dạng này. Chạy lại Monitor với --chat --setup-uploads.") from None
    except Exception:
        raise _Error(_INVALID) from None
    return out.finish()
