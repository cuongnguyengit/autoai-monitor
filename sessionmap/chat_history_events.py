"""Opt-in historical activity for one validated root transcript and time interval.

Tool payloads are private by default. Only selected metadata and small source
changes can leave this module. It never opens a path named by a tool.
"""
from __future__ import annotations

import difflib
import json
import re
import stat
from pathlib import Path

from .chat_files import _EXT, _SKIP, _valid_name
from .codex import _classify, _command, _exec_id
from .common import timestamp
from .conversation import _display, _HIDDEN, _public

_LINE = 512 * 1024
_MAX_EVENTS = 80
_MAX_BYTES = 64 * 1024
_SHELL = {"bash", "powershell", "shell", "exec_command", "shell_command", "commandexecution"}
_CLAUDE_ROUTE = "Codex → exec → Claude"
_AGENTS = {"agent", "task", "spawn_agent", "send_message", "followup_task", "wait_agent",
           "close_agent", "subagentactivity", "collabagenttoolcall"}
_SAFE_TOOL = {"read", "glob", "grep", "skill", "askuserquestion", "websearch", "webfetch",
              "list_agents", "request_user_input", "search_query", "view_image", "exec", "wait"}
_RISK = re.compile(
    r"(?i)\b(?:api.?key|password|passwd|credentials?|token|secret|private.key|bearer|cookie|"
    r"authorization|instructions?|system.prompt|reasoning|thinking)\b|https?://|[\w.-]+@[\w.-]+|"
    r"(?:[a-z]:[\\/]|/(?:home|users|root)/)|[A-Za-z0-9+/=_-]{36,}|[\x00-\x08\x0b-\x1f]")
_PROGRAM = re.compile(
    r"(?i)^\s*(git|python[3]?|pytest|node|npm|pnpm|yarn|cargo|go|dotnet|rg|grep|cat|ls|"
    r"get-content|get-childitem|select-string|claude|codex|bash|pwsh|powershell)(?:\.exe)?(?=\s|$)"
    r"(?:\s+(-m\s+pytest|status|diff|log|test|check|build|run test|run build)(?=\s|$))?")


def _rows(path):
    with path.open("rb") as stream:
        while line := stream.readline(_LINE + 1):
            if len(line) > _LINE:
                while line and not line.endswith(b"\n"):
                    line = stream.readline(_LINE + 1)
                yield {}
                continue
            try:
                value = json.loads(line)
            except (ValueError, RecursionError):
                value = None
            yield value if isinstance(value, dict) else {}


def _dict(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (ValueError, RecursionError):
            return {}
    return value if isinstance(value, dict) else {}


def _public_text(text, limit=2000):
    if isinstance(text, str):
        text = text.replace("\r\n", "\n")
    if not isinstance(text, str) or len(text) > limit or _RISK.search(text) or _HIDDEN.search(text):
        return ""
    return _display(text)


def _source_name(raw, cwd):
    # Only show a source basename, never user directories or a path outside the project.
    if not isinstance(raw, str) or not raw or not isinstance(cwd, str):
        return ""
    path, base = raw.replace("\\", "/"), cwd.replace("\\", "/").rstrip("/") + "/"
    if cwd and path.startswith(base):
        path = path[len(base):]
    parts = path.split("/")
    if any(not _valid_name(p) or p.lower() in _SKIP for p in parts):
        return ""
    return _public_text(parts[-1], 100) if Path(path).suffix.lower() in _EXT else ""


def _diff(name, data, cwd):
    raw = data.get("file_path") or data.get("path")
    patch = data.get("diff")
    if name == "apply_patch":
        raw_patch = data.get("patch") or data.get("input")
        if isinstance(raw_patch, str) and raw_patch.count("*** Update File: ") == 1:
            match = re.search(r"(?m)^\*\*\* Update File: ([^\r\n]+)\r?\n", raw_patch)
            if match:
                raw = match[1]
                patch = raw_patch[match.end():].split("\n*** ", 1)[0]
    file = _source_name(raw, cwd)
    if not file or file.lower().endswith((".md", ".mdx", ".rst")):
        return ""
    if name == "edit":
        before, after = data.get("old_string"), data.get("new_string")
        if not before or not _public_text(before) or not isinstance(after, str) or (after and not _public_text(after)):
            return file
        old, new = before.splitlines(), after.splitlines()
    elif isinstance(patch, str) and len(patch) <= 6000:
        # Keep changed lines only, never context or entire newly written files.
        old = [s[1:] for s in patch.splitlines() if s.startswith("-") and not s.startswith("---")]
        new = [s[1:] for s in patch.splitlines() if s.startswith("+") and not s.startswith("+++")]
    else:
        return file
    if not old or len(old) + len(new) > 50:
        return file
    lines = difflib.unified_diff(old, new, "a/" + file, "b/" + file, n=0, lineterm="")
    return _public_text("\n".join(lines), 3000) or file


def _calls_claude(data):
    # The parser may retain a command for joining IDs. Never copy it into a chat event.
    candidate = {}
    _classify(candidate, _command(data.get("cmd") or data.get("command")))
    return candidate.get("kind") == "bridge"


def _describe(name, data, cwd):
    lower = name.lower()
    if lower in _SHELL:
        cmd = data.get("command") or data.get("cmd")
        if isinstance(cmd, list) and cmd:
            cmd = cmd[-1] if len(cmd) > 2 and cmd[-2] in ("-Command", "-c", "-lc") else cmd[0]
        match = _PROGRAM.match(cmd) if isinstance(cmd, str) else None
        executable = " ".join(match[0].strip().split()) if match else ""
        return "command", "Chạy lệnh", executable
    if lower in ("edit", "write", "multiedit", "apply_patch", "filechange"):
        return "diff", "Thay đổi tệp", _diff(lower, data, cwd)
    if lower in _AGENTS:
        role = data.get("subagent_type") or data.get("agent_type") or data.get("agentType")
        role = role if role in ("explorer", "worker", "general-purpose", "Explore", "Plan", "default") else ""
        return "agent", "Agent phụ", " · ".join(filter(None, [role, "Chạy nền" if data.get("run_in_background") else ""]))
    if lower in ("todowrite", "update_plan", "plan", "exitplanmode"):
        steps = data.get("plan") or data.get("todos")
        lines = []
        for item in steps[:20] if isinstance(steps, list) else []:
            if isinstance(item, dict):
                label = _public_text(item.get("step") or item.get("content"), 200)
                if label:
                    lines.append(("✓ " if item.get("status") == "completed" else "• ") + label)
        return "plan", "Kế hoạch", "\n".join(lines)
    file = _source_name(data.get("file_path"), cwd) if lower == "read" else ""
    return "tool", name if lower in _SAFE_TOOL else "Công cụ", file


def _finish(event, result, output=None):
    if not event or event["status"] != "running":
        return
    code = result.get("exit_code", result.get("exitCode"))
    if event["kind"] == "command":
        # Extract only numeric exit and test counts. Never relay stdout, stderr or script arguments.
        text = output[:8192] if isinstance(output, str) else ""
        if type(code) is not int:
            match = re.search(r"(?im)^(?:exit code: |process exited with code )(-?\d{1,9})\b", text)
            code = int(match[1]) if match else None
        if event["title"] != _CLAUDE_ROUTE:
            summary = re.findall(r"\b\d{1,6} (?:passed|failed|skipped|errors?)\b", text)[:5]
            if type(code) is int:
                summary.append(f"Mã thoát {code}")
            event["detail"] = "\n".join(filter(None, (event["detail"], " · ".join(summary))))
    failed = (result.get("is_error") or result.get("error") or result.get("success") is False
              or result.get("status") in ("failed", "error", "declined", "interrupted")
              or type(code) is int and code != 0)
    event["status"] = "error" if failed else "done"


def activities(provider, paths, start, end):
    """Return only tools started in [start, end] on the caller-validated root."""
    if (provider not in ("codex", "claude") or type(start) is not int or type(end) is not int
            or not 0 < start < end < 10**15):
        return []
    events, thread = {}, None
    wrappers, redundant, markers = {}, set(), {}

    def begin(uid, now, name, args, *, native=False, started=None):
        if not isinstance(uid, str) or not uid or len(uid) > 200 or not isinstance(name, str):
            return None
        if uid not in events and len(events) < _MAX_EVENTS:
            kind, title, detail = _describe(name, args, cwd)
            events[uid] = dict(id=f"history-{len(events)+1}", time=now, kind=kind,
                               title=title, detail=detail, status="running")
        event = events.get(uid)
        if event and provider == "codex" and name.lower() in _SHELL and _calls_claude(args):
            launch = started if started is not None else event["time"]
            if start <= launch <= end:
                if event["title"] != _CLAUDE_ROUTE:
                    event.update(kind="command", title=_CLAUDE_ROUTE, detail="", status="running", time=launch)
                if native:
                    # Desktop can emit a nested command after its outer exec has already yielded.
                    owners = [key for key, (a, b) in wrappers.items()
                              if a <= launch and (b is None or launch <= b)]
                    marker = _exec_id(_command(args.get("command")))
                    if marker:
                        same = [key for key, value in markers.items() if value == marker and key not in redundant]
                        if len(same) == 1:
                            owners = same
                    if len(owners) == 1 and owners[0] != uid:
                        redundant.add(owners[0])
        return event

    for source in paths:
        path = Path(source)
        if (path.suffix != ".jsonl" or path.parent.name == "subagents" or path.stem.startswith("agent-")
                or path.is_symlink() or not stat.S_ISREG(path.lstat().st_mode)):
            continue
        rows = _rows(path)
        cwd = ""
        if provider == "codex":
            head = next(rows, {})
            meta = _dict(head.get("payload"))
            if (head.get("type") != "session_meta" or not meta.get("id") or meta.get("parent_thread_id")
                    or _dict(meta.get("source")).get("subagent") or meta.get("subagent_history_start_ordinal")
                    or thread and meta["id"] != thread):
                continue
            thread, cwd = meta["id"], meta.get("cwd", "")
        for row in rows:
            now = timestamp(row.get("timestamp"))
            if now is None or now < start or now > end or not _public(row):
                continue
            kind = row.get("type")
            if provider == "claude":
                if (row.get("sessionId", path.stem) != path.stem or row.get("isMeta") or row.get("isSidechain")
                        or row.get("agentId") or row.get("isCompactSummary")):
                    continue
                if kind == "progress":
                    uid = row.get("parentToolUseID") or row.get("toolUseID")
                    ev = events.get(uid) if isinstance(uid, str) else None
                    elapsed = _dict(row.get("data")).get("elapsedTimeSeconds")
                    if (ev and ev["status"] == "running" and ev["kind"] in ("command", "agent")
                            and type(elapsed) in (int, float) and 0 <= elapsed <= 86400):
                        prefix = ev["detail"].split("\n", 1)[0]
                        ev["detail"] = prefix + f"\nĐã chạy {elapsed:g} giây"
                    continue
                if row.get("parentToolUseID"):
                    continue
                cwd = row.get("cwd") or cwd
                msg = _dict(row.get("message"))
                blocks = msg.get("content")
                if (kind not in ("user", "assistant") or msg.get("role", kind) != kind
                        or not _public(msg) or not isinstance(blocks, list)):
                    continue
                for block in blocks:
                    if not isinstance(block, dict) or not _public(block):
                        continue
                    if kind == "assistant" and block.get("type") == "tool_use":
                        begin(block.get("id"), now, block.get("name"), _dict(block.get("input")))
                    if kind == "user" and block.get("type") == "tool_result":
                        uid = block.get("tool_use_id")
                        if isinstance(uid, str):
                            _finish(events.get(uid), block, block.get("content"))
                continue
            p = _dict(row.get("payload"))
            if (not _public(p) or p.get("thread_id", thread) != thread or p.get("agent_id")
                    or p.get("role") in ("system", "developer", "user")):
                continue
            typ, uid = p.get("type"), p.get("call_id")
            if kind == "response_item" and typ in ("function_call", "custom_tool_call"):
                args = _dict(p.get("arguments")) if typ == "function_call" else {"input": p.get("input")}
                ev = begin(uid, now, p.get("name"), args)
                if ev and ev["title"] in ("exec", _CLAUDE_ROUTE):
                    wrappers[uid] = [now, None]
                    if ev["title"] == "exec" and (marker := _exec_id(p.get("input"))):
                        markers[uid] = marker
            elif kind == "response_item" and typ in ("function_call_output", "custom_tool_call_output"):
                if isinstance(uid, str):
                    if uid in wrappers:
                        wrappers[uid][1] = now
                        if not str(p.get("output")).startswith("Script running with cell ID"):
                            markers.pop(uid, None)
                    _finish(events.get(uid), p, p.get("output"))
            elif kind == "event_msg" and typ in ("item_started", "item_completed"):
                item = _dict(p.get("item"))
                tool = item.get("type")
                if not _public(item) or not isinstance(tool, str) or tool.lower() not in (
                        "commandexecution", "filechange", "subagentactivity", "collabagenttoolcall", "plan"):
                    continue
                changes = item.get("changes")
                data = changes[0] if tool.lower() == "filechange" and isinstance(changes, list) and changes else item
                ev = begin(item.get("id"), now, tool, _dict(data), native=True,
                           started=timestamp(p.get("started_at_ms")))
                if typ == "item_completed":
                    _finish(ev, item, item.get("aggregated_output") or item.get("aggregatedOutput"))
            elif kind == "event_msg" and typ in ("exec_command_begin", "exec_command_end"):
                ev = begin(uid, now, "exec_command", p, native=True)
                if typ == "exec_command_end":
                    _finish(ev, p, p.get("aggregated_output"))
            elif kind == "event_msg" and typ in ("context_compacted", "turn_aborted"):
                ev = begin(f"{typ}-{now}", now, "notice", {})
                if ev:
                    ev.update(kind="notice", status="done",
                              title="Đã thu gọn ngữ cảnh" if typ == "context_compacted" else "Đã dừng lượt")

    result, remaining = [], _MAX_BYTES - 2
    for uid, event in sorted(events.items(), key=lambda pair: pair[1]["time"]):
        if uid in redundant:
            continue
        remaining -= len(json.dumps(event, ensure_ascii=False).encode()) + 2
        if remaining < 0:
            break
        result.append(event)
    return result
