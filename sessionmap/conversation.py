"""On-demand, display-only history from already selected local transcript files."""
from __future__ import annotations

import json
import os
import re
from collections import deque
from pathlib import Path
from threading import Lock

from .common import timestamp


_MAX_TEXT = 16_000
UPLOAD_MANIFEST = "AutoAI attachment metadata: "
_BOUNDARY = "\n\n<autoai_read_only_files>\n"
_HIDDEN = re.compile(
    r"(?im)^\s*(?:#\s*AGENTS\.md instructions\b|\[Request interrupted by user|"
    r"Message Type:\s*(?:NEW_TASK|MESSAGE|FINAL_ANSWER)\b|"
    r"<(?:environment_context|user_instructions|instructions|system[-_]reminder|"
    r"developer_message|subagent_notification|turn_aborted|skill|command-[\w-]+|"
    r"local-command[\w-]*|task-notification|teammate-message|tool_result|analysis|think(?:ing)?)\b|"
    r"This session is being continued from a previous conversation|"
    r"A(nother)? language model started to solve this problem)"
)
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff\u202a-\u202e\u2066-\u2069]")
_PEM = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S)
_SECRET = re.compile(
    r"""(?ix)\b(?:authorization|cookie|set-cookie)["']?[ \t]*[:=][^\r\n]*"""
    r"""|\b(?:bearer|basic)\s+\S+"""
    r"""|\b(?:sk-|gh[pousr]_|github_pat_|xox[baprs]-|AIza|AKIA|ASIA)[\w-]{8,}"""
    r"""|\beyJ[\w-]+\.[\w-]+\.[\w-]+"""
    r"""|://[^\s/@:]+:[^\s/@]+@"""
    r"""|\b(?:[\w-]{1,64}[_-])?(?:pass(?:word|wd)|api[_ -]?key|secret|token|access[_-]?key|"""
    r"""client[_-]?secret)["']?\s*[:=]\s*(?:"[^"\n]*"|'[^'\n]*'|[^\s,;]+)"""
)


def _display(text):
    text = _CONTROL.sub("", text).strip()
    text = _PEM.sub("[redacted]", text)
    text = _SECRET.sub("[redacted]", text)
    if len(text) > _MAX_TEXT:
        text = text[:_MAX_TEXT - 16].rstrip() + "\n[… đã rút gọn]"
    return text


def _uploads(content):
    """Expose only bounded display metadata. Never return raw blocks, paths or upload handles."""
    parts = [content] if isinstance(content, str) else (
        [b.get("text") for b in content if isinstance(b, dict) and b.get("type") in ("text", "input_text")]
        if isinstance(content, list) else [])
    for part in parts:
        if not isinstance(part, str):
            continue
        at = part.find(_BOUNDARY + UPLOAD_MANIFEST)
        if at < 0:
            continue
        start = at + len(_BOUNDARY + UPLOAD_MANIFEST)
        line = part[start:start + 24000].partition("\n")[0]
        try:
            items = json.loads(line)
            if not isinstance(items, list) or not 1 <= len(items) <= 8:
                return []
            result = []
            for item in items:
                name, size, note = item["name"], item["size"], item.get("note", "")
                if (not isinstance(name, str) or not 0 < len(name) <= 200 or re.search(r"[/\\:]", name)
                        or not isinstance(note, str) or len(note) > 340
                        or type(size) is not int or not 0 < size <= 25 * 1024**2):
                    return []
                result.append({"name": _display(name), "size": size, "note": _display(note)})
            return result
        except (ValueError, TypeError, KeyError, RecursionError, AttributeError):
            return []
    return []


def _text(content, role):
    if isinstance(content, str):
        parts = [content]
    elif isinstance(content, list):
        allowed = ("text", "input_text" if role == "user" else "output_text")
        parts = [b.get("text") for b in content if isinstance(b, dict) and b.get("type") in allowed]
    else:
        return ""
    if role == "user":
        parts = [t.partition(_BOUNDARY)[0] for t in parts if isinstance(t, str)
                 and not re.fullmatch(r'\s*<(?:image(?: name=[^>]{0,512})?|/image)>\s*', t)]
    return "\n".join(t.strip() for t in parts if isinstance(t, str) and not _HIDDEN.search(t)).strip()


def _rows(path):
    with path.open("rb") as stream:
        for ordinal, line in enumerate(stream):
            try:
                record = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if isinstance(record, dict):
                yield ordinal, record


def _public(record):
    return (record.get("channel") in (None, "final")
            and record.get("phase") in (None, "final_answer", "final")
            and not record.get("is_compact_summary"))


# Native Claude JSONL uses compact scalar headers before the message and
# its first content block. Match only at the root and only across simple
# fields, never inside quoted tool text or nested metadata. Unusual layouts
# and non-native JSON take the regular decoder path.
_SCALARS = rb'(?:"[A-Za-z0-9_-]{1,60}":(?:"[^"\\\r\n]{0,180}"|true|false|null|\d{1,18}),){0,8}?'
_CLAUDE_KIND = re.compile(rb'^\{' + _SCALARS + rb'"type":"([a-zA-Z0-9_-]+)"')
_CLAUDE_TOOL = re.compile(
    rb'^\{' + _SCALARS + rb'"message":\{' + _SCALARS + rb'"content":\[\{'
    rb'(?:"tool_use_id":"[a-zA-Z0-9_-]{1,180}",)?"type":"(?:tool_result|tool_use|server_tool_use)"'
)


def _claude_skip(line):
    kind = _CLAUDE_KIND.match(line, 0, 1024)
    if kind and kind[1] not in (b"user", b"assistant"):
        return True
    return _CLAUDE_TOOL.match(line, 0, 2048) is not None


def _message(role, text, time, uploads):
    text = _display(text)
    if text:
        return {"role": role, "text": text, "time": time, **({"uploads": uploads} if uploads else {})}


def _claude_message(path, line):
    try:
        row = json.loads(line)
    except (ValueError, RecursionError):
        return None
    if not isinstance(row, dict):
        return None
    child = path.parent.name == "subagents" and path.stem.startswith("agent-")
    role, msg = row.get("type"), row.get("message")
    if (role not in ("user", "assistant") or not isinstance(msg, dict)
            or msg.get("role", role) != role or not _public(row) or not _public(msg)):
        return None
    if any(row.get(flag) for flag in ("isMeta", "isCompactSummary", "queueTranscriptOnly",
                                      "sourceToolAssistantUUID", "isApiErrorMessage", "toolUseResult")):
        return None
    if child:
        # A spawned agent's instructions are a tool argument, not a human message.
        if role == "user" or row.get("agentId") != path.stem[6:]:
            return None
    elif row.get("isSidechain") or row.get("agentId"):
        return None
    if role == "assistant" and (msg.get("model") == "<synthetic>" or
                                msg.get("stop_reason") not in (None, "end_turn", "stop_sequence")):
        return None
    content = msg.get("content")
    if isinstance(content, list) and any(isinstance(b, dict) and b.get("type") in
                                         ("tool_use", "tool_result", "server_tool_use") for b in content):
        return None
    text = _text(content, role)
    if text:
        return _message(role, text, timestamp(row.get("timestamp")), _uploads(content) if role == "user" else [])


# Only byte offsets are retained. File contents and rendered messages are never
# cached. Re-validate and decode the selected rows on every page request.
_INDEX_MIN = 8 * 1024 * 1024
_INDEX_MAX = 10000
_INDEX = deque(maxlen=12)
_INDEX_LOCK = Lock()


def _signature(stream):
    st = os.fstat(stream.fileno())
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


def _claude_page(paths, before, limit):
    page = deque(maxlen=limit)
    seen = 0
    for path in paths:
        with path.open("rb", buffering=256 * 1024) as stream:
            signature = _signature(stream)
            key = (path, signature)
            collect = signature[2] >= _INDEX_MIN
            if collect:
                with _INDEX_LOCK:
                    known = next((positions for version, positions in _INDEX if version == key), None)
                if known is not None:
                    end = len(known) if before is None else min(len(known), max(0, before - seen))
                    start = max(0, end - limit)
                    chunk = []
                    for position in known[start:end]:
                        stream.seek(position)
                        message = _claude_message(path, stream.readline())
                        if not message:
                            break
                        chunk.append(message)
                    if len(chunk) == end - start and _signature(stream) == signature:
                        page.extend(chunk)
                        seen += end
                        continue
                    stream.seek(0)
                    collect = False
            offsets = []
            offset = 0
            for line in stream:
                if before is not None and seen >= before:
                    return {"messages": list(page), "before": seen - len(page) or None}
                position, offset = offset, offset + len(line)
                if _claude_skip(line):
                    continue
                message = _claude_message(path, line)
                if message:
                    page.append(message)
                    seen += 1
                    if collect:
                        offsets.append(position)
                        collect = len(offsets) <= _INDEX_MAX
            if collect and _signature(stream) == signature:
                with _INDEX_LOCK:
                    _INDEX.append((key, tuple(offsets)))
    return {"messages": list(page), "before": seen - len(page) or None}


def _codex(paths):
    thread = pending = last_user = None
    for path in paths:
        rows = _rows(path)
        _, header = next(rows, (None, {}))
        meta = header.get("payload")
        if header.get("type") != "session_meta" or not isinstance(meta, dict) or not meta.get("id"):
            continue
        thread = thread or meta["id"]
        if meta["id"] != thread:
            continue
        skip = meta.get("subagent_history_start_ordinal")
        skip = skip if type(skip) is int and skip > 0 else 0
        source = meta.get("source")
        child = meta.get("parent_thread_id") or (isinstance(source, dict) and source.get("subagent"))
        for ordinal, row in rows:
            p = row.get("payload")
            if (ordinal < skip or row.get("type") not in ("response_item", "event_msg")
                    or not isinstance(p, dict) or (p.get("thread_id") and p["thread_id"] != thread)):
                continue
            if child and not skip and p.get("thread_id") != thread:
                continue  # No reliable boundary between inherited and own messages.
            kind, time = p.get("type"), timestamp(row.get("timestamp"))
            if kind in ("task_complete", "task_started", "turn_aborted"):
                if kind == "task_complete" and not pending:
                    final = _text(p.get("last_agent_message"), "assistant")
                    if final:
                        pending = ("assistant", final, time, [])
                if pending and kind != "turn_aborted":
                    yield pending
                pending = last_user = None
                continue
            if kind in ("function_call", "custom_tool_call", "web_search_call", "local_shell_call"):
                pending = None
                continue
            if kind == "message":
                role, content = p.get("role"), p.get("content")
            elif kind in ("user_message", "agent_message"):
                role = "user" if kind == "user_message" else "assistant"
                content = p.get("message")
            else:
                continue
            if role not in ("user", "assistant") or not _public(p) or not _public(row):
                continue
            text = _text(content, role)
            if not text:
                continue
            if role == "user":
                if pending:
                    yield pending
                    pending = None
                # The two Codex record formats often mirror the same human message.
                if last_user and last_user[0] == text and last_user[1] != kind:
                    last_user = None
                    continue
                last_user = (text, kind)
                yield role, text, time, _uploads(content)
            else:
                last_user = None
                # Hold a single response until the turn boundary. Earlier, unphased
                # assistant text followed by a tool call is progress, not the answer.
                pending = (role, text, time, [])
    if pending:
        yield pending


def history(provider: str, paths: list[Path], *, before: int | None = None, limit: int = 60) -> dict:
    """Read the last page before an exclusive message ordinal. Never persist text."""
    if provider not in ("codex", "claude"):
        raise ValueError("Unsupported conversation provider")
    limit = max(1, min(limit, 100))
    if provider == "claude":
        return _claude_page(paths, before, limit)
    messages = deque(maxlen=limit)
    seen = 0
    for role, text, time, uploads in _codex(paths):
        if before is not None and seen >= before:
            break
        message = _message(role, text, time, uploads)
        if message:
            messages.append(message)
            seen += 1
    return {"messages": list(messages), "before": seen - len(messages) or None}
