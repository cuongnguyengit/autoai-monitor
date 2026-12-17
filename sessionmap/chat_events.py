"""Bounded public progress and one-shot decisions for a running local CLI turn."""
from __future__ import annotations

import base64
import json
import os
import stat
import time
from pathlib import Path
from uuid import uuid4

from .conversation import _display
from .chat_files import _valid_name, _root, _FLAGS, _allowed

KINDS = {"tool", "command", "diff", "agent", "image", "notice", "plan", "approval", "question"}
DENY = {"decision": "deny", "answers": {}}


def _short(value, size):
    if not isinstance(value, str):
        value = json.dumps(value, ensure_ascii=False, default=str)
    return _display(value)[:size]


def record(job, raw):
    if not isinstance(raw, dict):
        return
    events = job["events"]
    key = _short(raw.get("id") or str(uuid4()), 160)
    kind = raw.get("kind")
    event = dict(id=key, kind=kind if kind in KINDS else "tool",
                 title=_short(raw.get("title") or "Hoạt động", 200),
                 detail=_short(raw.get("detail") or "", 16000),
                 status=raw.get("status") if raw.get("status") in ("running", "error") else "done",
                 time=int(time.time()*1000))
    if key in events:
        previous = events[key]
        event["time"] = previous["time"]
        if previous["detail"] and previous["detail"] != event["detail"]:
            event["detail"] = _display(previous["detail"] + "\n" + event["detail"])
    events[key] = event
    while len(events) > 80 or sum(len(e["detail"]) for e in events.values()) > 130000:
        del events[next(iter(events))]
    job["updates"] += 1


def _check(text, size, *, required=False):
    if (not isinstance(text, str) or len(text) > size or (required and not text.strip())
            or _display(text) != text.strip()):
        raise ValueError("Không thể hiển thị đầy đủ nội dung để duyệt.")
    return text


def request_details(raw, permission):
    if not isinstance(raw, dict) or raw.get("kind") not in ("question", "approval"):
        raise ValueError
    ask = raw["kind"] == "question"
    if not ask and permission not in ("ask", "edit", "full"):
        raise ValueError
    req = dict(id=str(uuid4()), kind=raw["kind"], title=_check(raw.get("title"), 240, required=True),
               detail=_check(raw.get("detail", ""), 12000, required=not ask), questions=[])
    if ask:
        questions = raw.get("questions")
        if not isinstance(questions, list) or not 1 <= len(questions) <= 12:
            raise ValueError
        seen = set()
        for question in questions:
            uid = _check(question["id"], 160, required=True)
            if uid in seen or uid in ("__proto__", "constructor", "prototype"):
                raise ValueError
            seen.add(uid)
            item = dict(id=uid, header=_check(question.get("header") or "", 140),
                        question=_check(question["question"], 2000, required=True),
                        options=[], multiSelect=question.get("multiSelect") is True)
            options = question.get("options") or []
            if not isinstance(options, list) or len(options) > 20:
                raise ValueError
            for opt in options:
                item["options"].append(dict(label=_check(opt["label"], 300, required=True),
                                            description=_check(opt.get("description") or "", 1000)))
            req["questions"].append(item)
    if len(json.dumps(req, ensure_ascii=False)) > 40000:
        raise ValueError
    return req


def response(req, payload):
    if payload.get("decision") == "deny":
        return DENY.copy()
    if payload.get("decision") != "allow":
        raise ValueError
    result = {}
    if req["kind"] == "question":
        data = payload.get("answers")
        if not isinstance(data, dict) or set(data) != {q["id"] for q in req["questions"]}:
            raise ValueError
        for q in req["questions"]:
            values = data[q["id"]]
            if (not isinstance(values, list) or not 1 <= len(values) <= (20 if q["multiSelect"] else 1)
                    or any(not isinstance(t, str) or not t.strip() or len(t) > 3000 or "\0" in t for t in values)):
                raise ValueError
            result[q["id"]] = values
    return {"decision": "allow", "answers": result}


def image(root, name):
    """Only explicit in-project raster files. Never fetch remote or embedded URLs."""
    invalid = "Chỉ xem được ảnh PNG, JPEG, GIF hoặc WebP trong project, tối đa 3 MiB."
    try:
        root = _root(root)
        if not isinstance(name, str) or not 0 < len(name) <= 1024:
            raise ValueError
        raw = Path(name)
        if raw.is_absolute():
            raw = raw.relative_to(root)
        pieces = raw.parts
        if len(pieces) > 16 or not pieces or raw.suffix.lower() not in {".png", ".jpg", ".jpeg", ".gif", ".webp"}:
            raise ValueError
        path = root
        for i, part in enumerate(pieces):
            if not _valid_name(part):
                raise ValueError
            path /= part
            info = path.lstat()
            if getattr(info, "st_file_attributes", 0) & _FLAGS:
                raise ValueError
            if i+1 < len(pieces) and not (_allowed(part, info, True) or
                    (part.casefold() in {"outputs", "artifacts", "generated", "generated_images"}
                     and stat.S_ISDIR(info.st_mode))):
                raise ValueError
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or path.resolve(strict=True) != path:
            raise ValueError
        with path.open("rb") as f:
            current = os.fstat(f.fileno())
            if not os.path.samestat(info, current) or current.st_nlink != 1 or path.resolve(strict=True) != path:
                raise ValueError
            data = f.read(3*1024*1024+1)
        if len(data) > 3*1024*1024:
            raise ValueError
        fmt = next((kind for prefix, kind in ((b"\x89PNG\r\n\x1a\n", "png"), (b"\xff\xd8\xff", "jpeg"),
                    (b"GIF87a", "gif"), (b"GIF89a", "gif")) if data.startswith(prefix)), None)
        if not fmt and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            fmt = "webp"
        if not fmt:
            raise ValueError
        return {"mime": "image/"+fmt, "data": base64.b64encode(data).decode("ascii")}
    except (OSError, RuntimeError, ValueError):
        raise ValueError(invalid) from None
