"""On-demand, display-only history from already selected local transcript files."""
from __future__ import annotations

import json
import re
from collections import deque
from pathlib import Path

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


def _claude(paths):
    for path in paths:
        child = path.parent.name == "subagents" and path.stem.startswith("agent-")
        for _, row in _rows(path):
            role, msg = row.get("type"), row.get("message")
            if (role not in ("user", "assistant") or not isinstance(msg, dict)
                    or msg.get("role", role) != role or not _public(row) or not _public(msg)):
                continue
            if any(row.get(flag) for flag in ("isMeta", "isCompactSummary", "queueTranscriptOnly",
                                              "sourceToolAssistantUUID", "isApiErrorMessage", "toolUseResult")):
                continue
            if child:
                # A spawned agent's instructions are a tool argument, not a human message.
                if role == "user" or row.get("agentId") != path.stem[6:]:
                    continue
            elif row.get("isSidechain") or row.get("agentId"):
                continue
            if role == "assistant" and (msg.get("model") == "<synthetic>" or
                                        msg.get("stop_reason") not in (None, "end_turn", "stop_sequence")):
                continue
            content = msg.get("content")
            if isinstance(content, list) and any(isinstance(b, dict) and b.get("type") in
                                                 ("tool_use", "tool_result", "server_tool_use") for b in content):
                continue
            text = _text(content, role)
            if text:
                yield role, text, timestamp(row.get("timestamp")), _uploads(content) if role == "user" else []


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
    messages = deque(maxlen=max(1, min(limit, 100)))
    seen = 0
    stream = _codex(paths) if provider == "codex" else _claude(paths)
    for role, text, time, uploads in stream:
        if before is not None and seen >= before:
            break
        text = _display(text)
        if text:
            messages.append({"role": role, "text": text, "time": time, **({"uploads": uploads} if uploads else {})})
            seen += 1
    return {"messages": list(messages), "before": seen - len(messages) or None}
