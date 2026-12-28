"""Read Codex rollouts without retaining prompts, shell output or inherited history."""
from __future__ import annotations

import json
import re
import shlex
from pathlib import Path

from .common import safe, timestamp
from .codex_titles import topic
from .claude_invocation import coworker_call, coworker_receipt, python_claude_call, resolve_coworkers
from .project_hints import ProjectHints


_CLAUDE = re.compile(
    r"""^\s*(?:\$\w+\s*=\s*)?(?:&\s*)?(?:(?P<quote>['"])(?:[^'"\r\n]+[\\/])?|(?:[^\s"';&|]+[\\/])?)"""
    r"""(?:claude(?:\.exe|\.cmd|\.ps1)?|(?P<router>cc-account(?:\.exe)?))(?(quote)(?P=quote))"""
    r"""(?(router)\s+(?:terminal|run\s+auto))(?=\s|$)""",
    re.I,
)
_MANAGEMENT = re.compile(
    r"^\s+(?:plugin|plugins|mcp|auth|agents|config|setup-token|doctor|install|update|upgrade|"
    r"help|--help|-h|--version|-v)(?=\s|$|[;&|])", re.I,
)
# Skip examples inside strings, PowerShell here-strings and comments when looking
# for a real print-mode invocation in a pipeline. Only inspect recorded shell items.
_PIPE_PART = re.compile(
    r"""(?ims)@'\r?\n.*?^'@|@"\r?\n.*?^"@|<\#.*?\#>|\#[^\r\n]*"""
    r"""|[`\\].|'(?:''|[^'])*'|"(?:[`\\].|[^"`\\])*" """
    r"""|(?P<separator>[;|\r\n]|&&)""",
    re.X,
)
_SKILL = re.compile(
    r"""^\s*(?:Get-Content|cat|type|head)\s+[^;|&\r\n]*?(?:^|[\\/\s"'])skills[\\/]([A-Za-z0-9._-]+)[\\/]SKILL\.md(?=$|[\s"'])""",
    re.I,
)
_SHELL_TOOLS = {"exec_command", "shell", "shell_command", "powershell", "bash"}
_EXEC_ID = re.compile(r"""--session-id(?:=|\s+)["']?([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})\b""", re.I)


def _exec_id(text):
    """For de-duplicating a yielded exec only, never for inferring a session target."""
    matches = set(_EXEC_ID.findall(text)) if isinstance(text, str) else set()
    return matches.pop().lower() if len(matches) == 1 else None


def _command(value):
    """Extract just the script from a shell argv, or an actual direct invocation."""
    if isinstance(value, str):
        return value
    if not isinstance(value, list) or not value or not all(isinstance(s, str) for s in value):
        return ""
    if re.search(r"(?:^|[\\/])(?:claude(?:\.exe|\.cmd|\.ps1)?|cc-account(?:\.exe)?)$", value[0], re.I):
        return shlex.join(value)
    if any(arg.lower().endswith("cc_cowork.py") for arg in value[:6]) and re.search(
            r"(?:^|[\\/])(?:py|python(?:3(?:\.\d+)?)?)(?:\.exe)?$", value[0], re.I):
        return shlex.join(value)
    if re.search(r"(?:^|[\\/])(?:pwsh|powershell|bash|sh|zsh|cmd)(?:\.exe)?$", value[0], re.I):
        if len(value) >= 3 and value[-2].lower() in {"-c", "-lc", "-command", "/c"}:
            return value[-1]
    return ""


def _claude_call(cmd):
    """Inspect shell command positions only. Quoted examples and comments are not calls."""
    if not re.search(r"claude|cc-account", cmd, re.I):
        return ""
    start, found = 0, []
    def consider(end):
        part = cmd[start:end].strip()
        match = _CLAUDE.match(part)
        if not match or _MANAGEMENT.match(part[match.end():]):
            return
        args = part[match.end():]
        if (start or match["router"]) and not re.search(r"(?:^|\s)(?:-p|--print)(?=\s|$)", args):
            return
        found.append(part)
    for token in _PIPE_PART.finditer(cmd):
        if token.lastgroup == "separator":
            consider(token.start())
            start = token.end()
    consider(len(cmd))
    # Never assign the output of a multi-invocation script to just one child.
    return found[0] if len(found) == 1 else ""


def _classify(event, cmd):
    if call := coworker_call(cmd):
        event["_cowork"] = call
        if call[0] != "job":
            event.update(kind="bridge", name="claude")
    elif command := _claude_call(cmd) or python_claude_call(cmd):
        event.update(kind="bridge", name="claude", _command=command)
        if ("--no-session-persistence" in command and "--input-format" in cmd and
                "stream-json" in cmd and "control_request" in cmd and "initialize" in cmd and
                not re.search(r"\buser\b", cmd, re.I)):
            event["initialize"] = True
    elif match := _SKILL.match(cmd):
        event.update(kind="skill", name=safe(match[1], "skill"))


def _object(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return {}
    return value if isinstance(value, dict) else {}


def _num(value):
    return value if isinstance(value, int) and value > 0 else 0


def _result(value):
    if isinstance(value, list):
        return "\n".join(t for v in value
                         if isinstance(t := v.get("text") if isinstance(v, dict) else v, str))
    return value if isinstance(value, str) else ""


def _usage(raw):
    inp, out = _num(raw.get("input_tokens")), _num(raw.get("output_tokens"))
    read = _num(raw.get("cached_input_tokens"))
    write = _num(raw.get("cache_write_input_tokens"))
    return {
        "input": max(0, inp - read - write), "read": read, "write": write, "output": out,
        "reasoning": _num(raw.get("reasoning_output_tokens")),
        "total": _num(raw.get("total_tokens")) or inp + out,
    }


def _tool_event(p, ts, turn, pending, hints, cwd):
    typ, cid = p.get("type"), safe(p.get("call_id"))
    if typ in ("function_call", "custom_tool_call"):
        name = safe(p.get("name"), "tool")
        namespace = safe(p.get("namespace"))
        event = dict(kind="agent" if name == "spawn_agent" else "tool",
                     name=f"{namespace}.{name}" if namespace else name, start=ts, end=None)
        if name == "exec" and (marker := _exec_id(p.get("input"))):
            event["_exec_id"] = marker
        if name.lower() in _SHELL_TOOLS:
            args = _object(p.get("arguments"))
            hints.tool(args, cwd)
            _classify(event, _command(args.get("cmd") or args.get("command")))
            if event["kind"] == "bridge" and name.lower() == "exec_command":
                event["viaExec"] = True
        elif name.lower() in ("read_file", "list_dir", "grep_files", "view_image"):
            hints.tool(_object(p.get("arguments")), cwd)
        turn["events"].append(event)
        if cid:
            pending[cid] = event
    elif typ in ("function_call_output", "custom_tool_call_output"):
        event = pending.pop(cid, None)
        if event is None:
            return
        # A nested CommandExecution may already have supplied more precise bounds.
        if event["end"] is None:
            event["end"] = ts
        output = p.get("output")
        if event.get("_exec_id") and isinstance(output, str) and output.startswith("Script running with cell ID"):
            event["_yielded"] = True
        if "_cowork" in event:
            # Native CommandExecution output takes precedence over an outer
            # exec wrapper, which may only contain a process handle.
            if not event.get("_receipt"):
                event["_receipt"] = coworker_receipt(output if isinstance(output, dict) else _result(output))
        elif event["kind"] == "bridge":
            result = _result(output)
            if not event.get("_result"):
                event["_result"] = result
            elif result and result != event["_result"]:
                event["_result"] = [event["_result"], result]
        if event["kind"] == "agent" and "target" not in event:
            if target := safe(_object(output).get("agent_id")):
                event["target"] = target
        if isinstance(output, str) and re.match(r"(?:Exit code: |Process exited with code )-?[1-9]", output):
            event["error"] = True


def _completed(p, ts, turn, pending):
    item = _object(p.get("item"))
    event = pending.get(safe(item.get("id")))
    if item.get("type") == "SubAgentActivity" and item.get("kind") == "started":
        target = safe(item.get("agent_thread_id"))
        if event and target:
            event.update(kind="agent", target=target)
    elif item.get("type") == "CommandExecution":
        # Desktop wraps real shell commands in a JavaScript exec tool. Nested
        # IDs differ from the outer one. Some commands finish after exec
        # yields, when a different tool is pending. Match at launch time.
        nested = dict(kind="tool", name="shell", start=timestamp(p.get("started_at_ms")),
                      end=timestamp(p.get("completed_at_ms")) or ts)
        _classify(nested, _command(item.get("command")))
        if item.get("exit_code") not in (None, 0, "0") or item.get("status") == "failed":
            nested["error"] = True
        elif nested["kind"] == "tool" and "_cowork" not in nested:
            return
        if "_cowork" in nested:
            receipt = coworker_receipt(item.get("aggregated_output"))
            if receipt:
                nested["_receipt"] = receipt
        if nested["kind"] == "bridge":
            if "_cowork" not in nested:
                nested["_result"] = _result(item.get("aggregated_output"))
            if str(item.get("id", "")).startswith("exec-"):
                nested["viaExec"] = True
            # An exec can yield before its shell even starts. Only coalesce that
            # wrapper when the recorded command carries the very same explicit ID.
            if event is None and (marker := _exec_id(nested.get("_command"))):
                matches = [e for e in turn["events"] if e.get("_yielded") and
                           e.get("_exec_id") == marker and e["kind"] == "tool"]
                if len(matches) == 1:
                    event = matches[0]
        if event is None:
            start = nested["start"]
            pool = turn["events"] if start is not None else pending.values()
            candidates = [e for e in pool
                          if (e["name"].rsplit(".", 1)[-1] in (_SHELL_TOOLS | {"exec"})
                              or ("_cowork" in nested and e.get("_cowork") == nested["_cowork"])
                              or e.get("_command") == nested.get("_command", ""))
                          and (start is None or (e["start"] is not None and e["start"] <= start
                                                 and (e["end"] is None or start <= e["end"])))]
            if len(candidates) == 1:
                event = candidates[0]
        if event is None:
            turn["events"].append(nested)
        elif nested["kind"] == "tool" and "_cowork" not in nested:
            event["error"] = True
        else:
            if nested["kind"] == "bridge" and (event["name"] in ("exec","exec_command") or
                                                event["name"].endswith(".exec")):
                nested["viaExec"] = True
            nested["start"] = nested["start"] or event["start"]
            event.update(nested)


def _header(stream):
    first = _object(stream.readline().decode("utf-8-sig", errors="replace"))
    return _object(first.get("payload")) if first.get("type") == "session_meta" else {}


def _segment(stream, meta):
    # A child starts with its OWN header, followed by parent headers, turns,
    # commands and even a synthetic abort. The ordinal is local to each file.
    skip = _num(meta.get("subagent_history_start_ordinal"))
    for ordinal, line in enumerate(stream, 1):
        if ordinal >= skip:
            yield line


def _lines(stream, meta, continuations, warnings):
    yield from _segment(stream, meta)
    for path in continuations:
        with path.open("rb") as extra:
            header = _header(extra)
            if header.get("id") != meta["id"]:
                warnings.append("Bỏ qua phần log thiếu hoặc sai mã phiên.")
                continue
            yield from _segment(extra, header)


def parse(path: Path, *, continuations=(), root: Path | None = None) -> dict | None:
    """Parse chronological segments as one thread, sharing usage and pending calls."""
    with path.open("rb") as stream:
        meta = _header(stream)
        thread = safe(meta.get("id"))
        if not thread:
            return None
        cwd = meta.get("cwd", "")
        hints = ProjectHints(root or cwd)
        source = _object(meta.get("source"))
        subagent = source.get("subagent") or source.get("subAgent")
        spawn = _object(_object(subagent).get("thread_spawn"))
        parent = next((p for p in (safe(meta.get("parent_thread_id")), safe(spawn.get("parent_thread_id")))
                       if p and p != thread), "")
        # Forked conversations can also share session_id or forked_from_id.
        # Only an explicit subagent source establishes an unparented child.
        orphan = not parent and isinstance(subagent, (str, dict)) and bool(subagent)
        label = safe(meta.get("agent_path") or spawn.get("agent_path")).rsplit("/", 1)[-1]
        fallback = None
        turns, warnings, pending, by_id = [], [], {}, {}
        seen, prev, current = set(), {}, None
        model = safe(meta.get("model"), "Codex")
        bad = 0
        for line in _lines(stream, meta, continuations, warnings):
            try:
                row = json.loads(line)
            except (ValueError, RecursionError):
                bad += 1
                continue
            if not isinstance(row, dict) or not isinstance(row.get("payload"), dict):
                bad += 1
                continue
            p = row["payload"]
            typ = row.get("type")
            kind = p.get("type") if typ in ("event_msg", "response_item") else typ
            if (fallback is None and not parent and not orphan and kind == "message" and p.get("role") == "user"
                    and p.get("thread_id", thread) == thread and isinstance(p.get("content"), list)):
                for block in p["content"]:
                    text = block.get("text") if isinstance(block, dict) else None
                    if isinstance(text, str) and text.strip() and not text.lstrip().startswith("<environment_context>"):
                        fallback = topic(text)
                        break
            if kind not in ("task_started", "task_complete", "turn_aborted", "turn_context", "token_count",
                            "token_usage_record", "function_call", "custom_tool_call", "function_call_output",
                            "custom_tool_call_output", "item_completed"):
                continue
            if p.get("thread_id") and p["thread_id"] != thread:
                continue
            ts = timestamp(row.get("timestamp"))
            if ts is None:
                bad += 1
                continue
            tid = safe(p.get("turn_id"))
            turn = by_id.get(tid) if tid else current
            if turn is None and current and current["status"] == "open" and kind != "task_started":
                turn = current
            if turn is None or (kind == "task_started" and not tid):
                turn = dict(start=ts, end=ts, status="open", events=[], _legacy=[], _native=False)
                turns.append(turn)
                current = turn
            if tid:
                by_id[tid] = turn
            if turn["status"] == "open":
                turn["end"] = max(turn["end"], ts)
            if kind in ("turn_context", "token_usage_record"):
                model = safe(p.get("model"), model)
            if kind == "turn_context" and isinstance(p.get("cwd"), str):
                cwd = p["cwd"]
                hints.add(cwd)
            if kind in ("task_complete", "turn_aborted"):
                duration = _num(p.get("duration_ms"))
                if duration and turn["start"] == ts:
                    turn["start"] = ts - duration
                turn["end"] = turn["start"] + duration if duration else ts
                turn["status"] = "aborted" if kind == "turn_aborted" else "error" if p.get("error") else "done"
            elif kind == "token_usage_record":
                if not isinstance(p.get("usage"), dict):
                    continue
                turn["_native"] = True
                rid = safe(p.get("response_id"))
                if rid and rid in seen:
                    continue
                if rid:
                    seen.add(rid)
                turn["events"].append(dict(kind="llm", name=model, start=None, end=ts, usage=_usage(p["usage"])))
            elif kind == "token_count":
                # Older CLIs only expose snapshots. Current ones emit both
                # schemas, sometimes with a lag while a tool call is running.
                info = _object(p.get("info"))
                total = _object(info.get("total_token_usage"))
                last = _object(info.get("last_token_usage"))
                if total:
                    now = _usage(total)
                    if now["total"] < prev.get("total", 0):
                        prev = {}
                        if "Bộ đếm token đã đặt lại." not in warnings:
                            warnings.append("Bộ đếm token đã đặt lại.")
                    usage = {k: max(0, v - prev.get(k, 0)) for k, v in now.items()}
                    prev = now
                else:
                    usage = _usage(last)
                if usage["total"]:
                    turn["_legacy"].append(dict(kind="llm", name=model, start=None, end=ts, usage=usage))
            elif kind == "item_completed":
                hints.codex_item(_object(p.get("item")), cwd)
                _completed(p, ts, turn, pending)
            elif typ == "response_item":
                _tool_event(p, ts, turn, pending, hints, cwd)
        if bad:
            warnings.append(f"Bỏ qua {bad} dòng log thiếu hoặc lỗi.")
        resolve_coworkers(turns)
        for turn in turns:
            for event in turn["events"]:
                event.pop("_exec_id", None)
                event.pop("_yielded", None)
            legacy = turn.pop("_legacy")
            if not turn.pop("_native") and legacy:
                turn["events"].extend(legacy)
                turn["events"].sort(key=lambda e: e["start"] or e["end"] or 0)
        raw = dict(id=thread, provider="codex", parent=parent or None, cwd=meta.get("cwd", ""),
                   title=fallback or "", label=label or "Codex", model=model, turns=turns, warnings=warnings,
                   projectHints=hints.result())
        if orphan:
            raw["orphan"] = True
        return raw
