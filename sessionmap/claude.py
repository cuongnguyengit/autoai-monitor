"""Read Claude Code's local JSONL. One API answer can span many assistant rows."""
from __future__ import annotations

import json
import re
from pathlib import Path

from .common import clean_title, safe, timestamp
from .project_hints import ProjectHints


# A shell tool can launch Codex in a pipeline, in a loop, or via the Claude plugin.
_CODEX = re.compile(
    r"""(?im)(?:^|[;&|(\n]|\b(?:do|then)\s+)\s*(?:(?:timeout\s+[\d.]+[smh]?|npx|command|time|&)\s+)*"""
    r"""(?:(?:["'](?:[^"'\r\n]*[/\\])?|(?:[^"'\s;|&]*[/\\])?)codex(?:\.cmd|\.exe)?["']?\s+(?:exec|review)\b"""
    r"""|node(?:\.exe)?\s+["']?[^"'\n;|&]*codex-companion\.mjs["']?\s+(?:task|review|adversarial-review)\b)"""
)
_IGNORE = (b'{"type":"api-request-blob"', b'{"type":"data-flow-records"')
_COMMANDS = {
    "ai-daily": "Tổng hợp đầu ngày", "ai-eod": "Tổng kết cuối ngày",
    "ai-health": "Kiểm tra hệ thống", "ai-review": "Review mã nguồn",
    "ai-spec": "Đặc tả tính năng", "ai-ticket": "Xử lý ticket",
}


def _command_title(text):
    # Only a known command identifier may choose a fixed label. Never use its arguments.
    match = re.search(r"<command-name>/?(ai-[a-z-]+)</command-name>", text[:300])
    if not match:
        match = re.match(r"^/(ai-[a-z-]+)(?:\s|$)", text)
    return _COMMANDS.get(match[1], "") if match else ""


def _usage(usage):
    if not isinstance(usage, dict):
        return None
    counts = {}
    for key, field in (("input", "input_tokens"), ("read", "cache_read_input_tokens"),
                       ("write", "cache_creation_input_tokens"), ("output", "output_tokens")):
        n = usage.get(field, 0)
        if type(n) is not int or n < 0:
            return None
        counts[key] = n
    if "input_tokens" not in usage and "output_tokens" not in usage:
        return None
    return dict(counts, reasoning=0, total=sum(counts.values()))


def _tool(block, time):
    name = safe(block.get("name"), "Tool")
    args = block.get("input")
    args = args if isinstance(args, dict) else {}
    event = {"kind": "tool", "name": name, "start": time, "end": None}
    if name in ("Task", "Agent"):
        event.update(kind="agent", name=safe(args.get("subagent_type"), name))
    elif name == "Skill":
        event.update(kind="skill", name=safe(args.get("skill"), name))
    elif name in ("Bash", "PowerShell", "Shell"):
        command = args.get("command")
        if isinstance(command, str) and _CODEX.search(command):
            event.update(kind="bridge", name="Codex", _command=command)
    return event


def _finish_tool(event, block, result, time):
    event["end"] = time
    if block.get("is_error") or result.get("interrupted"):
        event["error"] = True
    if event["kind"] == "agent":
        agent_id = safe(result.get("agentId"))
        if agent_id:
            event["target"] = "agent-" + agent_id
    if event["kind"] == "bridge":
        content = block.get("content")
        if isinstance(content, list):
            content = "\n".join(x["text"] for x in content
                                if isinstance(x, dict) and isinstance(x.get("text"), str))
        if isinstance(content, str):
            event["_result"] = content


def _agent_label(path):
    try:
        meta = json.loads(path.with_suffix(".meta.json").read_bytes())
        if isinstance(meta, dict):
            return safe(meta.get("agentType"), "Claude Code")
    except (OSError, ValueError):
        pass
    return "Claude Code"


def parse(path: Path, *, root: Path | None = None) -> dict | None:
    """Return a session, retaining only bridge evidence for the local link resolver."""
    child = path.stem.startswith("agent-")
    parent = safe(path.parent.parent.name) if child and path.parent.name == "subagents" else None
    if parent == path.stem:
        parent = None
    side_agent = None
    model = cwd = ""
    hints = ProjectHints(root)
    titles = {}
    warnings = set()
    requests, answers, tools = {}, {}, {}
    turns = []
    turn = None
    with path.open("rb") as stream:
        for line in stream:
            if line.startswith(_IGNORE):
                continue
            try:
                row = json.loads(line)
            except (ValueError, RecursionError):
                warnings.add("Bỏ qua dòng JSONL bị lỗi hoặc chưa ghi xong.")
                continue
            if not isinstance(row, dict):
                continue
            kind = row.get("type")
            # Session title rows have no timestamp and may recur after every turn.
            # Artifact labels, agent descriptions and user messages aren't titles.
            if kind in ("custom-title", "ai-title"):
                value = clean_title(row.get("customTitle" if kind == "custom-title" else "aiTitle"))
                if not child and row.get("sessionId", path.stem) == path.stem and value:
                    titles[kind] = value
                continue
            if kind not in ("api-request", "assistant", "user"):
                continue
            time = timestamp(row.get("timestamp"))
            if time is None:
                warnings.add("Thiếu mốc thời gian trong log.")
                continue
            if kind == "api-request":
                if isinstance(row.get("id"), str):
                    requests[row["id"]] = time
                continue
            if child and not parent:
                parent = safe(row.get("sessionId")) or None
                if parent == path.stem:
                    parent = None
            if not cwd and isinstance(row.get("cwd"), str):
                cwd = row["cwd"]
                if not root:
                    hints = ProjectHints(cwd)
            msg = row.get("message")
            if not isinstance(msg, dict):
                continue
            # A main transcript can also contain sidechain records. Recognize
            # a detached side file only if every message names the same agent.
            if not child and side_agent != "":
                agent = safe(row.get("agentId")) if row.get("isSidechain") is True else ""
                side_agent = agent if side_agent in (None, agent) else ""
            content = msg.get("content")
            blocks = [x for x in content if isinstance(x, dict)] if isinstance(content, list) else []
            results = [x for x in blocks if x.get("type") == "tool_result"]
            if kind == "user" and not results:
                if (row.get("isMeta") or row.get("isCompactSummary") or row.get("sourceToolAssistantUUID")
                        or row.get("queueTranscriptOnly")):
                    continue
                text = content if isinstance(content, str) else (blocks[0].get("text") if blocks else None)
                if isinstance(text, str) and text.startswith("[Request interrupted by user"):
                    if turn:
                        turn.update(status="aborted", end=max(turn["end"], time))
                    continue
                if not child and not turns and isinstance(text, str):
                    titles["command"] = _command_title(text)
            if row.get("cwd") != cwd:
                hints.add(row.get("cwd"))
            if turn is None or (kind == "user" and not results):
                turn = {"start": time, "end": time, "status": "open", "events": []}
                turns.append(turn)
            previous = turn["end"]
            turn["end"] = max(previous, time)
            if kind == "user":
                result = row.get("toolUseResult")
                for block in results:
                    event = tools.get(safe(block.get("tool_use_id")))
                    if event and event["end"] is None:
                        _finish_tool(event, block, result if isinstance(result, dict) else {}, time)
                continue
            if row.get("isApiErrorMessage") or msg.get("model") == "<synthetic>":
                turn["status"] = "error"
                continue

            # requestRef joins api-request.id. requestId is the provider's response ID.
            model = safe(msg.get("model"), model)
            key = (safe(msg.get("id")), safe(row.get("requestId")))
            event = answers.get(key) if any(key) else None
            if event is None:
                ref = row.get("requestRef")
                start = requests.get(ref) if isinstance(ref, str) else None
                if start is None or start > time:
                    start = previous if previous < time else None
                    warnings.add("Một số lượt Claude thiếu giờ bắt đầu API, thời gian là ước tính.")
                else:
                    turn["start"] = min(turn["start"], start)
                event = {"kind": "llm", "name": model or "Claude", "start": start, "end": time}
                turn["events"].append(event)
                if any(key):
                    answers[key] = event
            event["end"] = max(event["end"], time)
            usage = _usage(msg.get("usage"))
            if usage is not None:
                event["usage"] = usage
            # Each block can contain a different tool call even when usage is repeated.
            for block in blocks:
                tool_id = safe(block.get("id"))
                if block.get("type") != "tool_use" or not tool_id or tool_id in tools:
                    continue
                if block.get("name") in ("Read", "Write", "Edit", "MultiEdit", "NotebookEdit", "Glob",
                                         "Grep", "LS", "Bash", "PowerShell", "Shell"):
                    hints.tool(block.get("input"), row.get("cwd") or cwd)
                tools[tool_id] = _tool(block, time)
                turn["events"].append(tools[tool_id])
            stop = msg.get("stop_reason")
            if stop == "refusal":
                turn["status"] = "error"
            elif stop:
                turn["status"] = "open" if stop in ("tool_use", "pause_turn") else "done"

    if not turns:
        return None
    if any(e["kind"] == "llm" and "usage" not in e for t in turns for e in t["events"]):
        warnings.add("Một số phản hồi Claude thiếu thống kê token.")
    raw = {"id": path.stem, "provider": "claude", "parent": parent, "cwd": cwd,
           "title": titles.get("custom-title") or titles.get("ai-title") or titles.get("command", ""),
           "label": _agent_label(path) if child else "Claude Code", "model": model,
           "turns": turns, "warnings": sorted(warnings), "projectHints": hints.result()}
    if not parent and (child or side_agent):
        raw["orphan"] = True
        raw["title"] = ""
    return raw
