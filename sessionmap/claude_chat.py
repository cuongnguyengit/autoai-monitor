"""One Claude Code turn. Permission requests travel over the same stdin as the prompt."""
from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import threading
import time
from contextlib import contextmanager, suppress
from pathlib import Path

from .chat_images import encode_images
from .conversation import _display


_UUID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
_TOOLS = {"Read": "Đang đọc tệp…", "Glob": "Đang tìm tệp…", "Grep": "Đang tìm trong tệp…"}
_ALLOWED = ",".join(_TOOLS)
_COMMON = ["-p", "--verbose", "--output-format", "stream-json", "--include-partial-messages",
           "--safe-mode", "--strict-mcp-config", "--disallowedTools", "mcp__*",
           "--disable-slash-commands", "--no-chrome"]
_BASE = [*_COMMON, "--restricted"]
_FLAGS = [*_BASE, "--tools", _ALLOWED, "--allowedTools", _ALLOWED, "--permission-mode", "dontAsk",
          "--permission-prompts", "none"]
_EFFORTS = ("low", "medium", "high", "xhigh", "max")
_MODES = {"read": "dontAsk", "plan": "plan", "ask": "manual", "edit": "acceptEdits",
          "full": "bypassPermissions"}
_EDITS = ("Write", "Edit")
_SHELLS = ("Bash", "PowerShell")
# Agent is advertised as Task in the CLI handshake on some versions.
_AGENT_TOOLS = frozenset(("Task", "Agent"))
_TASK_TOOLS = _AGENT_TOOLS | {"TaskOutput", "TaskStop", "TaskCreate", "TaskUpdate", "TaskGet",
                              "TaskList", "TodoWrite", "ListAgents", "ToolSearch", "Monitor", "SendMessage"}
_INIT = {"type": "control_request", "request_id": "monitor-init", "request": {"subtype": "initialize"}}
_FAILED = "Không thể hoàn tất yêu cầu Claude Code."
_NO_INIT = "Claude Code chưa xác nhận phiên. Kiểm tra lịch sử trước khi gửi lại."
_NO_ACK = "Claude Code chưa xác nhận khởi tạo. Chưa gửi tin nhắn. Kiểm tra phiên bản CLI trên máy nguồn."
_MAX_STARTUP_ROWS = 64
_STARTUP_SECONDS = 60
_BAD_ID = "Claude Code trả về mã phiên không khớp. Đã dừng."
_TOOLS_ERROR = "Claude Code báo công cụ ngoài danh sách được phép. Đã dừng."
_INIT_TOOLS_ERROR = "Claude Code khởi tạo danh sách công cụ không đúng với quyền đã chọn. Đã dừng."
_CONTROL_ERROR = "Claude Code gửi yêu cầu cấp quyền không hợp lệ. Đã dừng."
_MCP_ERROR = "Chưa xác nhận được Claude Code đã từ chối công cụ không khả dụng. Đã dừng."
_TASK_ERROR = "Không xác nhận được tác vụ nền của Claude Code trong phiên này. Đã dừng."
_TOOL_NAME = re.compile(r"[a-zA-Z][a-zA-Z0-9_-]{0,127}")
_CODEX_HINT = ("In Monitor safe mode the codex:codex-rescue plugin agent is unavailable. "
               "When the user requests Codex, follow the project's routing checks and use the shell "
               "to invoke the installed codex-companion.mjs task or codex exec directly, within the "
               "user-authorized scope. Do not substitute a Claude agent for Codex. Do not repeat a "
               "handoff that has already started. Prefer a foreground call and wait for the output. "
               "Use read-only unless changes are explicitly authorized. For codex exec outside a Git "
               "repository, use --skip-git-repo-check. Report the actual result or the specific blocker.")
_MCP_NAME = re.compile(r"mcp__[a-zA-Z0-9_-]{1,128}__[a-zA-Z0-9_-]{1,128}")
_TOOL_ID = re.compile(r"[a-zA-Z0-9_-]{1,160}")
_RESUME_HINT = ("Only use tools available in this Monitor turn. Browser and MCP tools from earlier turns "
                "are unavailable. If you need one of them, explain the limitation instead of calling it.")
_ROUTING_ERROR = "Chưa xác nhận được chế độ chọn tài khoản của CC Auto. Kiểm tra cc-account session-routing status trên PC."
_OWNER_ERROR = ("CC Auto chưa xác định được tài khoản gốc của phiên. "
                "Kiểm tra phiên trong Claude Code trên máy nguồn. Chưa gửi tin nhắn.")


class _Diagnostic(Exception):
    """Only fixed, public text is allowed here. Never copy an SDK error string."""


def _models(response):
    rows = []
    for model in response.get("models", []):
        key = model.get("value")
        if not isinstance(key, str) or not re.fullmatch(
                r"(?:default|fable|opus|sonnet|haiku|claude-[a-z0-9.-]{2,64})(?:\[1m\])?", key):
            continue
        label = model.get("displayName")
        if not isinstance(label, str) or not re.fullmatch(r"[\w .()/+\[\]-]{1,80}", label):
            label = "Mặc định CLI" if key == "default" else key
        efforts = [level for level in _EFFORTS if level in (model.get("supportedEffortLevels") or [])]
        default = model.get("defaultEffort")
        rows.append(dict(id=key, label=label, efforts=efforts,
                         defaultEffort=default if default in efforts else "", default=key == "default"))
    return rows


def catalog(executable, cwd, home):
    """Ask the installed CLI to initialize, sending no user turn or inference request."""
    fallback = [dict(id="default", label="Mặc định CLI", efforts=[], defaultEffort="", default=True)]
    if not executable or (os.name == "nt" and Path(executable).suffix.lower() in (".cmd", ".bat")):
        return fallback
    env = dict(os.environ, CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1")
    try:
        cmd = _launcher(executable, env, home) + _FLAGS + [
            "--input-format", "stream-json", "--no-session-persistence"]
        with subprocess.Popen(cmd, cwd=cwd, env=env, shell=False, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                              encoding="utf-8", errors="replace", start_new_session=os.name != "nt",
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as process:
            try:
                with _tree(process):
                    output, _ = process.communicate(json.dumps(_INIT) + "\n", timeout=3.5)
            finally:
                if process.poll() is None:
                    process.kill()
        if process.returncode == 0:
            for line in output.splitlines():
                row = json.loads(line)
                result = row.get("response", {})
                if (row.get("type") == "control_response" and result.get("request_id") == _INIT["request_id"]
                        and result.get("subtype") == "success"):
                    return _models(result["response"]) or fallback
    except (OSError, ValueError, TypeError, AttributeError, KeyError, RuntimeError, subprocess.SubprocessError):
        pass
    return fallback


def _flags(options):
    mode = options.get("permission", "read")
    if not isinstance(mode, str) or mode not in _MODES:
        raise RuntimeError("Chế độ quyền Claude Code không hợp lệ.")
    allowed = set(_TOOLS)
    if mode == "read":
        flags = list(_FLAGS)
    else:
        allowed.add("AskUserQuestion")
        if mode in ("ask", "edit", "full"):
            allowed.update((*_SHELLS, *_EDITS))
        if mode == "full":
            allowed.update(_TASK_TOOLS)
        # --restricted rejects the native Full Access mode. Only the gated,
        # single-turn process may use that mode. Retain stdio for any prompts
        # Claude still requires, including managed rules and user questions.
        base = _COMMON if mode == "full" else _BASE
        flags = [*base, "--input-format", "stream-json", "--permission-prompts", "host",
                 "--permission-prompt-tool", "stdio", "--permission-mode", _MODES[mode],
                 "--tools", ",".join(sorted(allowed)), "--allowedTools", _ALLOWED]
        if mode in ("ask", "edit"):
            # Host prompts alone don't cover CLI-approved commands. Explicit ask
            # rules take precedence over a tool's default or acceptEdits behavior.
            rules = [*_SHELLS, *_EDITS]
            flags.extend(["--settings", json.dumps({"permissions": {"ask": rules}})])
    return mode, allowed, flags


def _selection(options, models):
    model, effort = options.get("model", ""), options.get("effort", "")
    selected = next((m for m in models if m["id"] == (model or "default")), None)
    if (not isinstance(model, str) or not isinstance(effort, str) or not selected
            or (effort and effort not in selected["efforts"])):
        raise RuntimeError("Model hoặc mức suy luận không được Claude Code liệt kê.")
    return (["--model", model] if model and model != "default" else []) + (["--effort", effort] if effort else [])


@contextmanager
def _tree(process):
    """Contain wrapper descendants before giving the CLI any prompt."""
    if os.name != "nt":
        def kill():
            with suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
        try:
            yield kill
        finally:
            kill()
        return

    import ctypes
    from ctypes.wintypes import BOOL, DWORD, HANDLE, LPCWSTR

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.argtypes = (ctypes.c_void_p, LPCWSTR)
    kernel.CreateJobObjectW.restype = HANDLE
    kernel.AssignProcessToJobObject.argtypes = (HANDLE, HANDLE)
    kernel.AssignProcessToJobObject.restype = BOOL
    kernel.TerminateJobObject.argtypes = (HANDLE, DWORD)
    kernel.CloseHandle.argtypes = (HANDLE,)
    job = kernel.CreateJobObjectW(None, None)
    try:
        if not job or not kernel.AssignProcessToJobObject(job, int(process._handle)):
            raise OSError()
        yield lambda: kernel.TerminateJobObject(job, 1)
    finally:
        if job:
            kernel.TerminateJobObject(job, 1)
            kernel.CloseHandle(job)


def _send(stream, data):
    stream.write(json.dumps(data, ensure_ascii=False, allow_nan=False) + "\n")
    stream.flush()


def _decode(line):
    try:
        row = json.loads(line)
    except ValueError:
        row = None
    if not isinstance(row, dict):
        raise _Diagnostic("Trình khởi chạy Claude Code trả về dữ liệu ngoài định dạng JSON.")
    return row


def _startup_notice(row):
    """Ignore only passive notifications. They never establish session identity."""
    kind, subtype = row.get("type"), row.get("subtype")
    reply = row.get("response")
    failed_reply = kind == "control_response" and isinstance(reply, dict) and reply.get("subtype") == "error"
    if (row.get("error") or row.get("errors") or row.get("is_error") or row.get("prevent_continuation")
            or kind == "error" or kind == "result" and subtype != "success" or failed_reply):
        # Claude can reject --resume before acknowledging initialize. Classify
        # locally, never forward SDK diagnostics, paths or account identifiers.
        details = [row.get("error"), row.get("result")]
        if failed_reply:
            details.append(reply.get("error"))
        if isinstance(row.get("errors"), list):
            details.extend(row["errors"][:8])
        reason = " ".join(s[:2048].lower() for s in details if isinstance(s, str))
        if "no conversation found" in reason or "session not found" in reason:
            raise _Diagnostic("Claude Code không tìm thấy phiên cần tiếp tục. Kiểm tra thư mục dự án và CLAUDE_CONFIG_DIR trên máy nguồn.")
        if "this session was started with" in reason or "--allow-account-switch" in reason:
            raise _Diagnostic("Tài khoản hiện tại khác tài khoản đã mở phiên. Hãy kiểm tra và xác nhận trong Claude Code trên máy nguồn.")
        if any(code in reason for code in ("authentication_failed", "authentication_error", "not logged in", "invalid api key")):
            raise _Diagnostic("Claude Code chưa xác thực được tài khoản trên máy nguồn.")
        if any(code in reason for code in ("rate_limit", "rate limit", "billing_error")):
            raise _Diagnostic("Claude Code báo đã chạm hạn mức hoặc có vấn đề thanh toán.")
        raise _Diagnostic("Claude Code từ chối khởi tạo phiên. Hãy thử mở phiên trong Claude Code trên máy nguồn.")
    if (row.get("permission_denials") or row.get("parent_tool_use_id") or row.get("tool_use_id")
            or row.get("request") or row.get("isReplay")):
        raise _Diagnostic(_NO_INIT)
    if kind == "rate_limit_event":
        info = row.get("rate_limit_info")
        if isinstance(info, dict) and info.get("status") == "rejected":
            raise _Diagnostic("Claude Code báo đã chạm hạn mức hoặc có vấn đề thanh toán.")
        return isinstance(info, dict) and info.get("status") in ("allowed", "allowed_warning")
    return kind == "keep_alive" or (kind == "system" and subtype in ("ui_invalidate", "status", "informational"))


def _initialize(process, session_id, prompt, images, stop=None):
    _send(process.stdin, _INIT)
    for _ in range(_MAX_STARTUP_ROWS):
        line = process.stdout.readline()
        if not line:
            raise _Diagnostic(_NO_ACK)
        if not line.strip():
            continue
        row = _decode(line)
        if _startup_notice(row):
            continue
        reply = row.get("response")
        if (row.get("type") != "control_response" or not isinstance(reply, dict)
                or reply.get("subtype") != "success" or reply.get("request_id") != _INIT["request_id"]):
            raise _Diagnostic(_NO_ACK)
        break
    else:
        raise _Diagnostic(_NO_ACK)
    if stop is not None and stop.is_set():
        return
    content = prompt
    if images:
        content = [{"type": "text", "text": prompt}] if prompt else []
        content.extend(dict(type="image", source=dict(type="base64", media_type=mime, data=data))
                       for mime, data in images)
        images.clear()
    _send(process.stdin, dict(type="user", session_id=session_id or "", parent_tool_use_id=None,
                              client_composed=True, message=dict(role="user", content=content)))


def _project_file(cwd, raw):
    if not isinstance(raw, str) or not raw or "\0" in raw:
        return False
    try:
        path = cwd / raw
        rel = path.relative_to(cwd)
        if not rel.parts or any(p.casefold() in {"..", ".git", ".agents", ".codex", ".claude", ".ssh"}
                                or p.casefold().startswith(".env") or ":" in p for p in rel.parts):
            return False
        return path.resolve() == path and (not path.exists() or path.is_file() and path.stat().st_nlink == 1)
    except (ValueError, RuntimeError, OSError):
        return False


def _question(data, emit):
    original = data.get("questions")
    if not isinstance(original, list) or not 1 <= len(original) <= 4:
        return None
    questions = []
    for index, item in enumerate(original):
        if not isinstance(item, dict):
            return None
        choices = item.get("options")
        if (not isinstance(choices, list) or not 1 <= len(choices) <= 8
                or any(not isinstance(o, dict) or not isinstance(o.get("label"), str) for o in choices)):
            return None
        options = [dict(label=o["label"], description=o.get("description", "")) for o in choices]
        q = dict(id=f"q{index + 1}", header=item.get("header", ""), question=item.get("question"),
                 options=options, multiSelect=item.get("multiSelect") is True)
        if not isinstance(q["question"], str) or not q["question"].strip():
            return None
        questions.append(q)
    reply = emit("request", dict(kind="question", title="Claude cần bạn lựa chọn", detail="",
                                 questions=questions))
    if not isinstance(reply, dict) or reply.get("decision") != "allow":
        return None
    answers = {}
    for q in questions:
        values = reply.get("answers", {}).get(q["id"])
        if (not isinstance(values, list) or not values or (not q["multiSelect"] and len(values) != 1)
                or not all(isinstance(v, str) and v.strip() and len(v) <= 4000 for v in values)):
            return None
        answers[q["question"]] = ", ".join(values)
    return dict(questions=original, answers=answers) if len(answers) == len(questions) else None


class _Host:
    """One-turn permission decisions. No approval is persisted or reused."""

    def __init__(self, stream, cwd, mode, allowed, emit, stop):
        self.stream, self.cwd, self.mode = stream, cwd.resolve(), mode
        self.allowed, self.emit, self.stop = allowed, emit, stop
        self.requests = set()
        self.calls = {}

    def _decide(self, name, data):
        detail = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)
        if len(detail) > 12000 or _display(detail) != detail:
            return None
        if name == "AskUserQuestion":
            return _question(data, self.emit)
        if name in _EDITS:
            if not _project_file(self.cwd, data.get("file_path")):
                return None
            if self.mode == "edit":
                return data
        if name in _SHELLS and (not isinstance(data.get("command"), str) or not data["command"].strip()
                               or data.get("run_in_background")
                               or data.get("dangerouslyDisableSandbox")):
            return None
        title = "Chạy lệnh " + name if name in _SHELLS else "Cho phép " + name
        reply = self.emit("request", dict(kind="approval", title=title, detail=detail, questions=[]))
        if name in _EDITS and not _project_file(self.cwd, data.get("file_path")):
            return None
        return data if isinstance(reply, dict) and reply.get("decision") == "allow" else None

    def respond(self, row):
        request_id, req = row.get("request_id"), row.get("request")
        if (not isinstance(request_id, str) or not request_id or request_id in self.requests
                or not isinstance(req, dict) or req.get("subtype") != "can_use_tool"):
            raise _Diagnostic(_CONTROL_ERROR)
        self.requests.add(request_id)
        name, data = req.get("tool_name"), req.get("input")
        result = None
        if name in self.allowed and isinstance(data, dict) and not req.get("agent_id"):
            result = self._decide(name, data)
        if result is not None and not self.stop.is_set():
            answer = {"behavior": "allow", "updatedInput": result}
        else:
            answer = {"behavior": "deny", "message": "Thao tác không được phê duyệt."}
        if not self.stop.is_set():
            _send(self.stream, {"type": "control_response", "response": {
                "subtype": "success", "request_id": request_id, "response": answer}})

    def event(self, uid, kind, title, detail, status):
        self.emit("event", dict(id=uid, kind=kind, title=title, detail=_display(detail)[:12000], status=status))

    def tool(self, block):
        uid, name, data = block.get("id"), block.get("name"), block.get("input")
        if not isinstance(uid, str) or not uid or not isinstance(data, dict):
            return
        if name in _AGENT_TOOLS:
            # Do not include child instructions or private context in activity cards.
            kind, detail = "agent", str(data.get("description") or "")[:240]
        elif name in _SHELLS:
            kind, detail = "command", data.get("command", "")
        elif name in _EDITS:
            kind, filename = "diff", data.get("file_path", "")
            old = data.get("old_string", "")
            new = data.get("new_string", data.get("content", ""))
            detail = f"--- {filename}\n+++ {filename}\n"
            if old:
                detail += "-" + old[:12000].replace("\n", "\n-") + "\n"
            detail += "+" + new[:12000].replace("\n", "\n+")
        else:
            kind = "tool"
            detail = json.dumps(data, ensure_ascii=False, indent=2)
        title = "Hỏi người dùng" if name == "AskUserQuestion" else name
        self.calls[uid] = (kind, title, data.get("file_path"))
        self.event(uid, kind, title, detail, "running")

    def result(self, block):
        uid = block.get("tool_use_id")
        call = self.calls.pop(uid, None)
        if not call:
            return
        kind, title, path = call
        output = block.get("content")
        if isinstance(output, list):
            output = "\n".join(b["text"] for b in output if isinstance(b, dict)
                               and b.get("type") == "text" and isinstance(b.get("text"), str))
        # The dashboard appends new detail to the input already shown for this ID.
        detail = output if isinstance(output, str) else ""
        failed = bool(block.get("is_error"))
        if kind == "agent":
            # Child receipts can include private paths and internal instructions.
            if failed and "Agent type 'codex:codex-rescue' not found" in detail:
                detail = "Plugin Codex không có trong chế độ an toàn. Claude có thể gọi Codex qua dòng lệnh."
            else:
                detail = "Claude Code không hoàn tất được tác vụ con." if failed else ""
        self.event(uid, kind, title, detail, "error" if failed else "done")
        if (not failed and title == "Read" and _project_file(self.cwd, path)
                and Path(path).suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".gif")):
            self.emit("image", dict(id=uid + ":image", path=str((self.cwd / path).resolve()), title=Path(path).name))


class _Tasks:
    """Track only work linked by Claude to this full-access turn."""

    def __init__(self):
        self.calls = {}
        self.started = {}
        self.foreground = set()
        self.notifications = set()
        self.consumed = set()
        self.pending_init = 0
        self.awaiting = 0

    def observe(self, row):
        ref, child = row.get("tool_use_id"), row.get("task_id")
        if not isinstance(ref, str) or not isinstance(child, str) or not child or row.get("isReplay"):
            return False
        if self.calls.get(ref) not in (*_AGENT_TOOLS, *_SHELLS, "Monitor"):
            return False
        run = row.get("run_id")
        if row["subtype"] == "task_started":
            if child in self.started and self.started[child] != (ref, run):
                raise _Diagnostic(_TASK_ERROR)
            self.started[child] = (ref, run)
            if self.calls[ref] in _SHELLS and row.get("is_backgrounded") is False:
                # A foreground shell already has a command card. Its CLI
                # bookkeeping task is not a second agent or a second action.
                self.foreground.add(child)
        elif self.started.get(child) != (ref, run):
            return False
        elif (row["subtype"] == "task_notification" and isinstance(run, str) and run
              and run not in self.notifications and run not in self.consumed):
            self.notifications.add(run)
            self.pending_init += 1
        if row.get("is_backgrounded") is True:
            self.foreground.discard(child)
        return child not in self.foreground

    def progress(self, row, host):
        # Claude Code emits tool_progress every ~30s for a long foreground
        # command. The synthetic heartbeat ID is not a new call or an agent.
        ref = row.get("parent_tool_use_id")
        if (not host or not isinstance(ref, str) or ref not in host.calls
                or row.get("isReplay") or row.get("agent_id") or row.get("permission_denials")
                or any(k in row for k in ("request", "response", "message", "result", "event"))):
            return False
        name = row.get("tool_name")
        expected = self.calls.get(ref)
        return (isinstance(name, str) and expected in host.allowed
                and (name == expected or (name in _AGENT_TOOLS and expected in _AGENT_TOOLS)))

    def child_message(self, row):
        ref, child = row["parent_tool_use_id"], row.get("agent_id")
        return (isinstance(ref, str) and isinstance(child, str) and self.calls.get(ref) in _AGENT_TOOLS
                and child in self.started and self.started[child][0] == ref
                and row["type"] in ("user", "assistant") and not row.get("isReplay")
                and not row.get("request") and not row.get("permission_denials"))

    def reinitialize(self):
        # The CLI can start its notification turn before writing the prior result.
        if not self.pending_init:
            raise _Diagnostic(_TASK_ERROR)
        self.pending_init -= 1
        self.awaiting += 1

    def followup(self, row, index):
        origin = row.get("origin")
        if (not self.awaiting or type(row.get("result_index")) is not int
                or row["result_index"] != index or not isinstance(origin, dict)
                or origin.get("kind") != "task-notification" or origin.get("producer") != "session-task"
                or not isinstance(origin.get("runId"), str) or origin["runId"] not in self.notifications):
            return False
        self.notifications.remove(origin["runId"])
        self.consumed.add(origin["runId"])
        self.awaiting -= 1
        return True


class _MissingTool:
    """A stale tool *proposal* from history must never enter the permission host.

    Claude Code 2.1.271 emits start, input deltas, final tool_use, then its own
    synchronous "No such tool" result. Require both native error fields before
    accepting any more output. No input, error strings or identifiers reach Chat.
    """

    def __init__(self, block, index, seen):
        self.uid, self.name, self.index = block.get("id"), block["name"], index
        self.mcp = self.name.startswith("mcp__")
        self.complete = False
        if (not isinstance(self.uid, str) or not _TOOL_ID.fullmatch(self.uid) or self.uid in seen
                or type(index) is not int or index < 0 or block.get("input") != {}):
            raise _Diagnostic(_MCP_ERROR)

    def consume(self, row):
        kind = row.get("type")
        if not self.complete and kind == "stream_event":
            event = row.get("event", {})
            delta = event.get("delta", {})
            if (event.get("type") == "content_block_delta" and type(event.get("index")) is int
                    and event["index"] == self.index
                    and delta.get("type") == "input_json_delta" and isinstance(delta.get("partial_json"), str)):
                return False
        message = row.get("message", {})
        content = message.get("content")
        if (message.get("role") != kind or not isinstance(content, list)
                or len(content) != 1 or not isinstance(content[0], dict)):
            raise _Diagnostic(_MCP_ERROR)
        block = content[0]
        if (not self.complete and kind == "assistant" and block.get("type") == "tool_use"
                and block.get("id") == self.uid and block.get("name") == self.name
                and isinstance(block.get("input"), dict)):
            meta = row.get("tool_use_meta")
            if "tool_use_meta" in row and (not isinstance(meta, list) or len(meta) != 1
                    or not isinstance(meta[0], dict) or meta[0].get("id") != self.uid):
                raise _Diagnostic(_MCP_ERROR)
            self.complete = True
            return False
        error = "Error: No such tool available: " + self.name
        disabled = f"{error}. {self.name} is disabled for this session, in subagents as well as here."
        if row.get("tool_use_result") == disabled:
            error = disabled
        meta = row.get("tool_result_meta")
        if "tool_result_meta" in row and (not isinstance(meta, list) or len(meta) != 1
                or not isinstance(meta[0], dict) or meta[0].get("id") != self.uid
                or meta[0].get("call_ended") not in (None, "target_unavailable")):
            raise _Diagnostic(_MCP_ERROR)
        if (self.complete and kind == "user" and block.get("type") == "tool_result"
                and block.get("tool_use_id") == self.uid and block.get("is_error") is True
                and block.get("content") == f"<tool_use_error>{error}</tool_use_error>"
                and row.get("tool_use_result") == error):
            return True
        raise _Diagnostic(_MCP_ERROR)


def _stream(lines, expected, emit, stop, host=None, *, initialized=None):
    confirmed = answer = None
    tools = set()
    allowed = host.allowed if host else _TOOLS
    mode = host.mode if host else "read"
    no_mcp = False
    pending = None
    rejected, referenced = set(), set()
    advertised = set()
    tasks = _Tasks()
    results = 0

    def tool(block, complete=False):
        name = block.get("name")
        if block.get("type") != "tool_use":
            raise _Diagnostic("Claude Code trả về loại nội dung chưa được Monitor hỗ trợ. Đã dừng.")
        if not isinstance(name, str) or name not in allowed:
            if isinstance(name, str) and (name in _TASK_TOOLS or name in ("Skill", "WebFetch", "WebSearch")):
                raise _Diagnostic(f"Công cụ {name} không khả dụng trong chế độ đang dùng. Đã dừng.")
            raise _Diagnostic(_TOOLS_ERROR)
        uid = block.get("id")
        if uid in rejected:
            raise _Diagnostic(_MCP_ERROR)
        if not uid or uid not in tools:
            emit("tool", _TOOLS.get(name, name))
            tools.add(uid)
        if host and complete:
            if isinstance(uid, str) and uid:
                tasks.calls[uid] = name
            host.tool(block)

    for index, line in enumerate(lines):
        if stop.is_set():
            return None
        if not confirmed and index >= _MAX_STARTUP_ROWS:
            raise _Diagnostic(_NO_INIT)
        if not line.strip():
            continue
        row = _decode(line)
        kind, subtype = row.get("type"), row.get("subtype")
        if not confirmed:
            if _startup_notice(row):
                continue
            if kind != "system" or subtype != "init":
                raise _Diagnostic(_NO_INIT)
        uid = row.get("session_id")
        if row.get("error") in ("authentication_failed", "authentication_error"):
            raise _Diagnostic("Claude Code chưa xác thực được tài khoản trên máy nguồn.")
        if row.get("error") in ("rate_limit", "rate_limit_error", "billing_error"):
            raise _Diagnostic("Claude Code báo đã chạm hạn mức hoặc có vấn đề thanh toán.")
        if (kind in ("permission_request", "error", "tool_use")
                or row.get("is_error") or row.get("error")
                or (row.get("permission_denials") and mode == "read")
                or (kind == "system" and str(subtype).startswith("hook"))):
            raise ValueError()
        if kind == "tool_progress" and row.get("parent_tool_use_id") is not None:
            if (not confirmed or uid != confirmed or pending or not tasks.progress(row, host)):
                raise _Diagnostic(_TASK_ERROR)
            # This is telemetry only. Never resolve an approval, expose its
            # description, or close the real tool before its tool_result.
            continue
        if row.get("parent_tool_use_id") or (row.get("agent_id") and kind in ("assistant", "user", "stream_event")):
            if (mode != "full" or not row.get("parent_tool_use_id") or not confirmed or uid != confirmed or pending
                    or not tasks.child_message(row)):
                raise _Diagnostic(_TASK_ERROR)
            # The parent receives and summarizes the result. A child's private
            # stream is never a root reply, an approval or another CLI session.
            continue
        if kind == "system" and subtype == "init":
            if ((confirmed and uid != confirmed) or not isinstance(uid, str) or not _UUID.fullmatch(uid)
                    or (expected and uid.lower() != expected.lower())):
                raise _Diagnostic(_BAD_ID)
            if (row.get("permissionMode") != _MODES[mode]
                    and not (mode == "ask" and row.get("permissionMode") == "default")):
                if mode == "full":
                    raise _Diagnostic("Claude Code chưa xác nhận Full Access. Đã dừng.")
                raise _Diagnostic(f"Claude Code chưa xác nhận chế độ quyền {_MODES[mode]}. Đã dừng.")
            if row.get("mcp_servers"):
                raise _Diagnostic("Claude Code vẫn bật máy chủ MCP. Đã dừng.")
            if (not isinstance(row.get("tools"), list)
                    or any(not isinstance(t, str) or t not in allowed for t in row["tools"])):
                raise _Diagnostic(_INIT_TOOLS_ERROR)
            if confirmed:
                if (pending or mode != "full" or row.get("mcp_servers") != []
                        or set(row["tools"]) != advertised):
                    raise _Diagnostic(_TASK_ERROR)
                tasks.reinitialize()
                continue
            advertised = set(row["tools"])
            no_mcp = row.get("mcp_servers") == []
            confirmed = uid
            if initialized is not None:
                initialized.set()
            emit("session", uid)
            continue
        if uid and uid != confirmed:
            raise _Diagnostic(_BAD_ID)
        if pending:
            if (uid != confirmed or row.get("tool_use_id") is not None or row.get("isReplay")
                    or row.get("parent_tool_use_id") is not None):
                raise _Diagnostic(_MCP_ERROR)
            if pending.consume(row):
                rejected.add(pending.uid)
                label = "Claude Code đã từ chối công cụ MCP" if pending.mcp else "Claude Code đã từ chối công cụ không khả dụng"
                pending = None
                host.event(f"monitor:denied:{len(rejected)}", "notice", label,
                           "Công cụ không chạy. Agent có thể tiếp tục bằng công cụ khác.", "error")
            continue
        direct_ref = row.get("tool_use_id")
        if direct_ref is not None:
            if direct_ref in rejected:
                raise _Diagnostic(_MCP_ERROR)
            referenced.add(direct_ref)
        if kind == "control_request":
            if not host or mode == "read" or results:
                raise _Diagnostic(_CONTROL_ERROR)
            ref = row.get("request", {}).get("tool_use_id")
            if ref in rejected:
                raise _Diagnostic(_MCP_ERROR)
            referenced.add(ref)
            host.respond(row)
        elif kind == "stream_event":
            event = row["event"]
            if event.get("type") == "error":
                raise ValueError()
            if event.get("type") == "content_block_start":
                block = event["content_block"]
                name = block.get("name")
                # A proposal is not an execution. Only continue past an absent
                # tool when the CLI proves it rejected this exact call.
                if (no_mcp and host and allowed and uid == confirmed and (answer is None or tasks.awaiting)
                        and direct_ref is None and row.get("parent_tool_use_id") is None and not row.get("isReplay")
                        and block.get("type") == "tool_use" and isinstance(name, str)
                        and ((expected and _MCP_NAME.fullmatch(name)) or
                             (mode == "full" and name not in advertised and not name.startswith("mcp__")
                              and _TOOL_NAME.fullmatch(name) and not (
                                  name in _AGENT_TOOLS and advertised & _AGENT_TOOLS)))):
                    pending = _MissingTool(block, event.get("index"), tools | referenced | rejected)
                    continue
                if block.get("type") not in ("text", "thinking", "redacted_thinking"):
                    tool(block)
            elif event.get("type") == "content_block_delta":
                delta = event["delta"]
                if delta.get("type") == "text_delta" and isinstance(delta.get("text"), str):
                    emit("delta", delta["text"])
        elif kind == "assistant":
            for block in row["message"]["content"]:
                if block.get("type") not in ("text", "thinking", "redacted_thinking"):
                    tool(block, complete=True)
        elif kind == "user" and host:
            content = row.get("message", {}).get("content", [])
            if isinstance(content, list):
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "tool_result":
                        ref = block.get("tool_use_id")
                        if ref in rejected:
                            raise _Diagnostic(_MCP_ERROR)
                        referenced.add(ref)
                        host.result(block)
        elif host and kind == "system" and subtype in ("task_started", "task_progress", "task_updated", "task_notification"):
            if mode == "full" and (uid != confirmed or not tasks.observe(row)):
                continue
            if subtype == "task_updated":
                continue
            status = "running" if subtype != "task_notification" else (
                "done" if row.get("status") == "completed" else "error")
            host.event(row.get("task_id", "task"), "agent", "Tác vụ Claude",
                       str(row.get("summary") or row.get("description") or ""), status)
        elif kind == "result":
            if subtype != "success" or not isinstance(row.get("result"), str):
                raise ValueError()
            if not results and isinstance(row.get("origin"), dict) and row["origin"].get("kind") == "task-notification":
                raise _Diagnostic(_TASK_ERROR)
            if results:
                if mode != "full" or uid != confirmed or not tasks.followup(row, results):
                    raise _Diagnostic(_TASK_ERROR)
            if not results or row["result"].strip():
                answer = row["result"]
            results += 1
            if host and mode != "read" and results == 1:
                host.stream.close()
            if host and mode == "plan":
                host.event("plan", "plan", "Kế hoạch", answer, "done")
    if not confirmed:
        raise _Diagnostic(_NO_INIT)
    if pending:
        raise _Diagnostic(_MCP_ERROR)
    if tasks.awaiting:
        raise _Diagnostic(_TASK_ERROR)
    if not answer or not answer.strip():
        raise _Diagnostic("Claude Code chưa trả về kết quả cuối cùng.")
    return answer


def _routing_data(executable, env, *args):
    # The router reads local metadata only. Never return its raw output to Chat.
    # Inspect can scan a large transcript. Status only reads the local policy.
    inspect = args[0] == "inspect"
    try:
        result = subprocess.run(
            [executable, "session-routing", *args], env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=45 if inspect else 5,
            check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        data = json.loads(result.stdout)
        if isinstance(data, dict):
            return data
    except subprocess.TimeoutExpired:
        raise RuntimeError("CC Auto phản hồi quá chậm. Chưa gửi tin nhắn. Hãy thử lại.") from None
    except (OSError, ValueError, RecursionError, subprocess.SubprocessError):
        pass
    raise RuntimeError(_OWNER_ERROR if inspect else _ROUTING_ERROR)


def _resume_profile(executable, env, session_id):
    # CC Auto resolves the original account AND organization, including aliases.
    # Its VS Code fork policy does not authorize transferring a print-mode turn.
    if not isinstance(session_id, str) or not _UUID.fullmatch(session_id):
        raise RuntimeError(_OWNER_ERROR)
    result = _routing_data(executable, env, "inspect", session_id)
    status, profile = result.get("status"), result.get("profile")
    if status == "matched" and isinstance(profile, str) and re.fullmatch(
            r"[a-z0-9][a-z0-9_-]{0,63}", profile) and not re.fullmatch(
            r"auto|con|prn|aux|nul|com[0-9]|lpt[0-9]", profile):
        return profile
    if status == "profile_unavailable":
        raise RuntimeError("CC Auto không tìm thấy hồ sơ khớp tài khoản gốc. "
                           "Kiểm tra đăng nhập tài khoản đó trên máy nguồn. Chưa gửi tin nhắn.")
    if status == "owner_conflict":
        raise RuntimeError("CC Auto thấy nhiều tài khoản gốc trong cùng phiên. "
                           "Hãy kiểm tra phiên trong Claude Code. Chưa gửi tin nhắn.")
    raise RuntimeError(_OWNER_ERROR)


def _launcher(executable: str, env: dict, home: Path, session_id: str | None = None) -> list[str]:
    if Path(executable).name.lower() != "cc-account.exe":
        env["CLAUDE_CONFIG_DIR"] = str(home)
        return [executable]

    # An explicit per-shell selection always wins. In print mode "terminal"
    # passes through the inherited environment without VS Code routing.
    if env.get("CLAUDE_CONFIG_DIR") or env.get("CC_AUTO_TERMINAL_ID"):
        return [executable, "terminal"]
    policy = _routing_data(executable, env, "status")
    if policy.get("automatic") is True and policy.get("mode") == "automatic":
        return [executable, "run", "auto"]
    if policy.get("automatic") is False:
        if policy.get("mode") == "native_fork" and policy.get("autoFork") is True:
            profile = "auto" if session_id is None else _resume_profile(executable, env, session_id)
            return [executable, "run", profile]
        if policy.get("mode") in ("protected", "approved_profiles"):
            return [executable, "terminal"]
    raise RuntimeError(_ROUTING_ERROR)


def run(executable: str, cwd: Path, home: Path, session_id: str | None, prompt: str,
        emit, stop: threading.Event, *, options=None, grant=None,
        images: tuple[bytes, ...] = ()) -> None:
    """Pass prompts over stdin and expose only the selected turn's display events."""
    if stop.is_set():
        return
    if os.name == "nt" and Path(executable).suffix.lower() in (".bat", ".cmd"):
        raise RuntimeError(_FAILED)
    if session_id is not None and (not isinstance(session_id, str) or not _UUID.fullmatch(session_id)):
        raise RuntimeError("Mã phiên Claude Code không hợp lệ.")
    if options is not None and not isinstance(options, dict):
        raise RuntimeError("Tùy chọn Claude Code không hợp lệ.")
    encoded = encode_images(images)
    mode, allowed, flags = _flags(options or {})
    if mode == "read" and encoded:
        flags += ["--input-format", "stream-json"]
    if mode == "full":
        from .full_access import require_grant
        require_grant(grant, "claude", cwd, session_id)
    if options and (options.get("model") or options.get("effort")):
        flags += _selection(options, catalog(executable, cwd, home))
    env = os.environ.copy()
    command = _launcher(executable, env, home, session_id)
    if stop.is_set():
        return
    command.extend(flags)
    hints = [_RESUME_HINT] if session_id else []
    if mode == "full":
        hints.append(_CODEX_HINT)
    if hints:
        command.extend(["--append-system-prompt", " ".join(hints)])
    if session_id is not None:
        command.extend(["--resume", session_id])
    finished = threading.Event()
    initialized, timed_out = threading.Event(), threading.Event()
    try:
        with subprocess.Popen(command, cwd=cwd, env=env, shell=False, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                              encoding="utf-8", errors="replace", start_new_session=os.name != "nt",
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as process:
            try:
                with _tree(process) as kill:
                    def watch():
                        deadline = time.monotonic() + _STARTUP_SECONDS
                        while not finished.wait(0.1):
                            if not initialized.is_set() and time.monotonic() >= deadline:
                                timed_out.set()
                                kill()
                                return
                            if stop.is_set():
                                kill()
                                return

                    watcher = threading.Thread(target=watch, daemon=True)
                    watcher.start()
                    try:
                        host = (_Host(process.stdin, cwd, mode, allowed, emit, stop)
                                if options is not None else None)
                        if mode != "read" or encoded:
                            _initialize(process, session_id, prompt, encoded, stop)
                        else:
                            process.stdin.write(prompt)
                        if mode == "read":
                            process.stdin.close()
                        answer = _stream(process.stdout, session_id, emit, stop, host, initialized=initialized)
                        if process.wait(timeout=10) != 0:
                            raise ValueError()
                    finally:
                        finished.set()
                        watcher.join()
            finally:
                if process.poll() is None:
                    process.kill()
        if not stop.is_set() and answer:
            emit("answer", answer)
    except Exception as error:
        if not stop.is_set():
            if timed_out.is_set():
                raise RuntimeError("Claude Code mất quá lâu để xác nhận phiên. Kiểm tra lịch sử trước khi gửi lại.") from None
            raise RuntimeError(str(error) if isinstance(error, _Diagnostic) else _FAILED) from None
