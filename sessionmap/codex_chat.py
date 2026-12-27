"""Local, one-turn Codex app-server client with bounded model discovery."""
from __future__ import annotations

import json
import os
import queue
import re
import subprocess
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID

from .chat_images import encode_images
from .conversation import _display


_OFF = ("hooks", "apps", "plugins", "remote_plugin", "multi_agent", "multi_agent_v2",
        "shell_tool", "unified_exec", "shell_snapshot", "code_mode", "browser_use",
        "in_app_browser", "computer_use", "image_generation", "view_image", "skill_mcp_dependency_install")
_EDIT_OFF = tuple(f for f in _OFF if f not in ("shell_tool", "unified_exec", "multi_agent", "image_generation"))
_DISABLED = {"read": _OFF, "plan": _OFF, "ask": _OFF, "edit": _EDIT_OFF,
             "full": (*_EDIT_OFF, "multi_agent")}
_WRITE = dict(network_access=False, writable_roots=[], exclude_tmpdir_env_var=True, exclude_slash_tmp=True)
_WINDOWS = os.name == "nt"
_POLICY = {"approvalPolicy": "on-request", "approvalsReviewer": "user"}
_ARTIFACT_SERVER = "monitor-artifacts"
_ARTIFACT_TOOLS = ("Artifact", "ArtifactData", "ArtifactComments")
_DENY = {
    "item/commandExecution/requestApproval": {"decision": "decline"},
    "item/fileChange/requestApproval": {"decision": "decline"},
    "item/permissions/requestApproval": {"permissions": {}, "scope": "turn"},
    "item/tool/requestUserInput": {"answers": {}},
    "item/tool/call": {"success": False, "contentItems": []},
    "mcpServer/elicitation/request": {"action": "decline", "content": None},
    "applyPatchApproval": {"decision": "abort"},
    "execCommandApproval": {"decision": "abort"},
}
_BUSY = "Phiên Codex đang được dùng ở nơi khác. Hãy đóng phiên đó trước khi tiếp tục."
_UNSAFE = "Không xác nhận được giới hạn quyền của Codex."
_MODEL = "Model hoặc mức suy luận không có trong danh sách hiện tại của Codex CLI."
_NOT_READY = "Sandbox Windows của Codex chưa sẵn sàng. Hãy cập nhật trong Codex hoặc chọn chế độ chỉ đọc."
_FAILED = "Codex không hoàn tất lượt chat. Hãy kiểm tra CLI và đăng nhập trên máy này."


def _diagnosis(error):
    """Classify diagnostics locally. Never forward a provider's message or request."""
    if not isinstance(error, dict):
        return _FAILED
    message = str(error.get("message", "")).lower()
    info = error.get("codexErrorInfo")
    status = None
    if isinstance(info, dict):
        info, detail = next(iter(info.items()), ("other", None))
        if isinstance(detail, dict):
            status = detail.get("httpStatusCode")
    if "active writer" in message or info == "activeTurnNotSteerable":
        return _BUSY
    if info == "unauthorized" or status == 401:
        return "Codex chưa được xác thực. Hãy kiểm tra đăng nhập CLI trên máy nguồn."
    if info in ("usageLimitExceeded", "rateLimitExceeded", "sessionBudgetExceeded") or status == 429:
        return "Codex đã chạm giới hạn sử dụng. Hãy kiểm tra hạn mức hoặc thử lại sau."
    if info == "contextWindowExceeded":
        return "Ngữ cảnh của phiên Codex đã đầy."
    if info == "sandboxError":
        return "Codex không khởi tạo được môi trường giới hạn quyền."
    if "reasoning" in message and "effort" in message:
        return "Codex từ chối mức suy luận hiện tại. Hãy kiểm tra cấu hình model và effort."
    if "model" in message and any(s in message for s in ("not supported", "unavailable", "not found", "access")):
        return "Model Codex đã chọn không khả dụng với cấu hình hoặc tài khoản hiện tại."
    if info == "badRequest" or status == 400:
        return "Dịch vụ Codex từ chối yêu cầu. Hãy kiểm tra model và phiên bản CLI."
    if type(status) is int and 400 <= status < 600:
        return f"Dịch vụ Codex trả về lỗi HTTP {status}."
    if info in ("httpConnectionFailed", "responseStreamConnectionFailed", "responseStreamDisconnected",
                "responseTooManyFailedAttempts", "serverOverloaded", "internalServerError"):
        return "Kết nối tới dịch vụ Codex bị gián đoạn. Hãy thử lại sau."
    return _FAILED


class _Failure(RuntimeError):
    """Only fixed, safe messages may be passed to the UI."""


class WriterBusy(_Failure):
    """The source is busy and no prompt has been sent. A user can opt into a fork."""


class _Stopped(Exception):
    pass


def _same(path, expected):
    return bool(path) and Path(path).resolve() == expected


def _thread(result, uid, cwd, *, private=False, fork=False, fork_source=False):
    thread = result["thread"]
    if (not _same(thread["cwd"], cwd) or thread.get("ephemeral") is not private
            or (not private and not fork and uid is not None and thread["id"] != uid)
            or ((private or fork) and (thread["id"] == uid or thread.get("forkedFromId") != uid
                                        or thread.get("parentThreadId")))
            or (private and thread.get("path"))
            or str(UUID(thread["id"])) != thread["id"]):
        raise _Failure("Phiên Codex không khớp thư mục hoặc mã phiên đã chọn.")
    status = thread["status"]["type"]
    if status == "active":
        if not fork_source:
            raise _Failure(_BUSY)
    elif status != "idle" and (private or fork or status != "notLoaded"):
        raise _Failure(_FAILED)
    return thread["id"]


def _artifact_server(cwd):
    from .artifact_setup import command
    node, *args = command(cwd)
    return dict(command=node, args=args, cwd=str(cwd),
                required=True, enabled=True, enabled_tools=list(_ARTIFACT_TOOLS),
                default_tools_approval_mode="approve")


def _check_artifact_tools(status, *, none=False):
    # Disabled entries remain visible in the native list. No other server may
    # be starting or expose tools when the user's message enters this thread.
    found = False
    if status.get("nextCursor"):
        raise _Failure(_UNSAFE)
    for row in status["data"]:
        if row.get("runtimeStatus") == "disabled" and not row.get("tools"):
            continue
        if (none or found or row.get("name") != _ARTIFACT_SERVER or row.get("runtimeStatus") != "connected"
                or row.get("httpOrigin") or row.get("pluginId") or row.get("toolsError")
                or not isinstance(row.get("tools"), dict) or set(row["tools"]) != set(_ARTIFACT_TOOLS)):
            raise _Failure(_UNSAFE)
        found = True
    if not found and not none:
        raise _Failure("Không kết nối được máy chủ artifact của workspace.")


def _disabled(mode, artifact):
    # Artifact tools belong to this one caller, never a delegated agent.
    base = _DISABLED[mode]
    return (*base, "multi_agent") if artifact and "multi_agent" not in base else base


def _options(config, mode="read", *, artifact=False):
    # An empty TOML table merges with existing servers. Disable each effective
    # server by name, without copying any commands, headers or environment.
    flags = config.get("features") or {}
    disabled = _disabled(mode, artifact)
    for feature in disabled:
        value = flags.get(feature, False)
        if isinstance(value, dict):
            value = value.get("enabled", False)
        if value:
            raise _Failure(_UNSAFE)
    if config.get("notify") or config.get("web_search") not in (None, "disabled"):
        raise _Failure(_UNSAFE)
    servers = config.get("mcp_servers") or {}
    if not isinstance(servers, dict):
        raise _Failure(_UNSAFE)
    if artifact and (mode not in ("edit", "full") or _ARTIFACT_SERVER in servers):
        raise _Failure(_UNSAFE)
    options = {"mcp_servers": {key: {"enabled": False, "required": False, "enabled_tools": []} for key in servers},
               "features": dict.fromkeys(disabled, False), "web_search": "disabled", "notify": []}
    if mode == "edit":
        options["sandbox_workspace_write"] = _WRITE
    if mode in ("edit", "full"):
        options["shell_environment_policy"] = {"inherit": "core", "ignore_default_excludes": False}
    return options


def _short(value, limit=12000):
    return _display(value[:16000])[:limit] if isinstance(value, str) else ""


def _preview(changes, cwd):
    """Require a complete single-use patch preview, with no links or outside paths."""
    if not changes:
        return None
    parts = []
    try:
        for change in changes:
            kind = change["kind"]
            if kind["type"] not in ("add", "update", "delete") or not change["diff"]:
                return None
            names = [change["path"]]
            if kind.get("move_path") or kind.get("movePath"):
                names.append(kind.get("move_path") or kind.get("movePath"))
            paths = []
            for name in names:
                if not isinstance(name, str) or not name or any(ord(ch) < 32 for ch in name):
                    return None
                path = cwd / name
                rel = path.relative_to(cwd)
                if not rel.parts or any(
                    p.casefold() in {"..", ".git", ".agents", ".codex", ".claude", ".ssh"}
                    or p.casefold().startswith(".env") or ":" in p for p in rel.parts
                ):
                    return None
                if path.resolve() != path or (path.exists() and (not path.is_file() or path.stat().st_nlink > 1)):
                    return None
                paths.append(str(rel))
            parts.append(kind["type"] + " " + " → ".join(paths) + "\n" + change["diff"])
    except (ValueError, KeyError, TypeError, OSError, RuntimeError):
        return None
    text = "\n\n".join(parts)
    return text if len(text) <= 6000 and _display(text) == text.strip() else None


def _questions(items):
    result = []
    for q in items:
        if q.get("isSecret") or not isinstance(q.get("id"), str) or not _short(q.get("question")):
            return []
        choices = [{"label": _short(o.get("label"), 250), "description": _short(o.get("description"), 500)}
                   for o in (q.get("options") or [])]
        result.append(dict(id=q["id"], header=_short(q.get("header"), 100), question=_short(q["question"], 2000),
                           options=choices, multiSelect=False))
    return result


def _text_output(data):
    if isinstance(data, dict):
        data = data.get("content")
    if isinstance(data, list):
        return "\n".join(_short(x.get("text")) for x in data
                         if isinstance(x, dict) and x.get("type") in ("inputText", "text", "output_text"))
    return _short(data)


class _Client:
    def __init__(self, proc, emit, stop, options=None, *, artifact=False, comment_only=False):
        self.proc, self.emit, self.stop = proc, emit, stop
        self.artifact = artifact
        self.comment_only = comment_only
        self.rich = options is not None and not comment_only
        self.options = options or {}
        self.mode = self.options.get("permission", "read")
        self.patches, self.finished, self.selection = {}, set(), {}
        self.outputs = {}
        self.policy = {"type": "readOnly", "networkAccess": False}
        self.limit = float("inf")
        self.messages = queue.SimpleQueue()
        self.seq = 0
        self.uid = self.turn = None
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self):
        try:
            for line in self.proc.stdout:
                self.messages.put(json.loads(line))
        except (OSError, ValueError, RecursionError):
            pass
        finally:
            self.messages.put(None)

    def send(self, **message):
        self.proc.stdin.write(json.dumps(message, ensure_ascii=False).encode("utf8") + b"\n")
        self.proc.stdin.flush()

    def event(self, uid, kind, title, detail, status):
        if self.rich:
            self.emit("event", dict(id=_short(uid, 150), kind=kind, title=_short(title, 160),
                                    detail=_short(detail), status=status))

    def item(self, item, done):
        kind, uid = item["type"], item.get("id")
        if self.comment_only and kind not in ("userMessage", "agentMessage", "reasoning", "contextCompaction"):
            raise _Failure(_UNSAFE)
        if not self.rich or not uid or uid in self.finished:
            return
        if done:
            self.finished.add(uid)
        status = "done" if done else "running"
        if (item.get("status") in ("failed", "declined", "interrupted") or item.get("error")
                or item.get("exitCode") or item.get("success") is False):
            status = "error"
        if kind == "commandExecution":
            if not done:
                self.outputs[uid] = ""
            # Some CLI versions send only deltas. Join them before applying
            # the display filter, including when a secret spans two chunks.
            buffered = self.outputs.pop(uid, None) if done else None
            output = _short(item.get("aggregatedOutput") or buffered)
            if item.get("exitCode") is not None:
                output += "\nMã thoát " + str(item["exitCode"])
            command = _short(item.get("command")) if buffered is None else ""
            self.event(uid, "command", "Chạy lệnh", command + "\n" + output, status)
        elif kind == "fileChange":
            changes = item.get("changes", [])
            if done:
                self.patches.pop(uid, None)
            else:
                self.patches[uid] = changes
            detail = _preview(changes, self.cwd)
            self.event(uid, "diff", "Thay đổi tệp", detail or "Không có bản xem trước đầy đủ.", status)
        elif kind == "plan":
            self.event(uid, "plan", "Kế hoạch", item.get("text"), status)
        elif kind in ("collabAgentToolCall", "subAgentActivity"):
            action = _short(item.get("tool") or item.get("kind"), 60)
            agent = _short(item.get("agentPath"), 120)
            if item.get("kind") == "interrupted":
                status = "error"
            elif item.get("kind") == "started":
                status = "running"
            if kind == "subAgentActivity" and item.get("agentThreadId"):
                uid = "agent-" + str(item["agentThreadId"])
            states = item.get("agentsStates") or {}
            lines = [_short(s.get("status"), 50) for s in states.values() if isinstance(s, dict)]
            self.event(uid, "agent", "Agent · " + action, "\n".join([agent, _short(item.get("model")), *lines]), status)
        elif kind in ("mcpToolCall", "dynamicToolCall", "functionCallOutput"):
            name = _short(item.get("tool") or item.get("name"), 100)
            if self.artifact and kind == "mcpToolCall":
                self.event(uid, "tool", name, "", status)
                return
            args = json.dumps(item["arguments"], ensure_ascii=False) if "arguments" in item else ""
            output = _text_output(item.get("result") or item.get("contentItems") or item.get("output"))
            self.event(uid, "tool", name or "Công cụ", args + "\n" + output, status)
        elif kind in ("imageGeneration", "imageView"):
            title = "Tạo ảnh" if kind == "imageGeneration" else "Xem ảnh"
            self.event(uid, "image", title, "", status)
            path = item.get("savedPath")
            if (kind == "imageGeneration" and status == "done" and isinstance(path, str)
                    and path and "://" not in path and not path.startswith(("//", "\\\\"))):
                local = self.cwd / path
                generated = self.home / "generated_images" / self.uid if self.uid and self.mode != "full" else None
                if ((local.is_relative_to(self.cwd) or (generated and local.is_relative_to(generated)))
                        and ".." not in local.parts
                        and local.suffix.lower() in {".png", ".jpg", ".jpeg", ".gif", ".webp"}):
                    self.emit("image", dict(id=uid, title=title, path=str(local)))

    def request(self, method, params):
        denied = _DENY.get(method)
        if (not self.rich or not self.turn or params.get("threadId") != self.uid
                or params.get("turnId") != self.turn or self.stop.is_set()):
            return denied
        if method == "item/tool/requestUserInput":
            questions = _questions(params.get("questions", []))
            if not questions:
                return denied
            reply = self.emit("request", dict(kind="question", title="Codex cần thêm thông tin",
                                             detail="", questions=questions)) or {}
            if self.stop.is_set() or reply.get("decision") != "allow":
                return denied
            answers = {}
            for q in questions:
                values = reply.get("answers", {}).get(q["id"])
                if not (isinstance(values, list) and len(values) == 1 and isinstance(values[0], str)
                        and 0 < len(values[0]) <= 6000):
                    return denied
                answers[q["id"]] = {"answers": values}
            return {"answers": answers}
        # An exec approval may authorize unsandboxed execution. Never accept
        # command, network, broad permission or session-wide requests.
        if method == "item/fileChange/requestApproval" and self.mode in ("ask", "edit"):
            changes = self.patches.get(params.get("itemId"))
            preview = _preview(changes, self.cwd)
            if not preview or params.get("grantRoot"):
                return denied
            reply = self.emit("request", dict(kind="approval", title="Cho phép thay đổi tệp một lần?",
                                              detail=preview, questions=[])) or {}
            if not self.stop.is_set() and reply.get("decision") == "allow" and _preview(changes, self.cwd) == preview:
                return {"decision": "accept"}
        return denied

    def receive(self, deadline, *, starting=False):
        while time.monotonic() < deadline:
            if self.stop.is_set():
                if not starting:
                    raise _Stopped
                # If stop raced with turn/start, get its ID before interrupting.
                deadline = min(deadline, time.monotonic() + 1)
            try:
                obj = self.messages.get(timeout=0.1)
            except queue.Empty:
                continue
            if not isinstance(obj, dict):
                raise _Failure(_FAILED)
            if "id" in obj and "method" in obj:
                # Server-initiated request IDs are independent of client RPC IDs.
                reply = self.request(obj["method"], obj.get("params") or {})
                if reply is None:
                    self.send(id=obj["id"], error={"code": -32601, "message": "Unsupported request"})
                else:
                    self.send(id=obj["id"], result=reply)
                    if reply == _DENY.get(obj["method"]):
                        self.emit("tool", "Đã từ chối yêu cầu ngoài phạm vi được phép.")
                continue
            return obj
        if self.stop.is_set():
            raise _Stopped
        raise _Failure("Đã hết thời gian chờ Codex.")

    def call(self, method, params):
        if self.stop.is_set():
            raise _Stopped
        self.seq += 1
        self.send(id=self.seq, method=method, params=params)
        deadline = min(time.monotonic() + 60, self.limit)
        while True:
            msg = self.receive(deadline)
            if msg.get("id") != self.seq:
                continue
            if "error" in msg:
                raise _Failure(_diagnosis(msg["error"]))
            return msg["result"]

    def initialize(self, home):
        self.home = home
        info = self.call("initialize", {"clientInfo": {"name": "autoai_monitor", "version": "1.0.0"}})
        if not _same(info["codexHome"], home):
            raise _Failure("Codex đang dùng sai thư mục dữ liệu.")
        self.send(method="initialized", params={})

    def models(self):
        # Page through the native catalog; a bundled catalog cannot establish
        # which model/effort pairs are available to this installation.
        result, cursors = {}, set()
        params = {"includeHidden": False, "limit": 100}
        for _ in range(32):
            page = self.call("model/list", params)
            for item in page["data"]:
                slug = item.get("model")
                if (item.get("hidden") or "text" not in item.get("inputModalities", ["text"])
                        or not isinstance(slug, str) or not re.fullmatch(r"[\w.:/-]{1,150}", slug)):
                    continue
                efforts = [option.get("reasoningEffort") for option in item.get("supportedReasoningEfforts", [])]
                choices = [e for e in efforts if isinstance(e, str) and re.fullmatch(r"[\w.-]{1,40}", e)]
                default = item.get("defaultReasoningEffort")
                result[slug] = dict(id=slug, label=_short(item.get("displayName"), 100) or slug,
                                    efforts=list(dict.fromkeys(choices)), default=bool(item.get("isDefault")),
                                    defaultEffort=default if default in choices else "")
            cursor = page.get("nextCursor")
            if not cursor:
                return list(result.values())
            if not isinstance(cursor, str) or cursor in cursors:
                break
            cursors.add(cursor)
            params["cursor"] = cursor
        raise _Failure(_MODEL)

    def select(self, config):
        model, effort = self.options.get("model", ""), self.options.get("effort", "")
        configured = config.get("model")
        if not (model or effort or (configured and config.get("model_provider") in (None, "openai"))):
            return
        models = self.models()
        chosen = next((m for m in models if m["id"] == (model or configured)), None)
        if not chosen:
            if model:
                raise _Failure(_MODEL)
            chosen = next((m for m in models if m["default"]), None)
            if not chosen:
                if effort:
                    raise _Failure(_MODEL)
                return
            if configured:
                self.emit("tool", "Đang dùng model mặc định của Codex CLI")
        if effort and effort not in chosen["efforts"]:
            raise _Failure(_MODEL)
        if model or effort or configured != chosen["id"]:
            self.selection["model"] = chosen["id"]
            effort = effort or chosen["defaultEffort"]
            if not effort and not self.rich:
                effort = "medium"  # compatibility with legacy model/list
        elif chosen["efforts"] and config.get("model_reasoning_effort") not in (None, *chosen["efforts"]):
            effort = chosen["defaultEffort"]
        if effort:
            self.selection["effort"] = effort

    def connect(self, uid, *, persistent_full=False, fork_from_locked=False):
        cwd = self.cwd
        edit = self.mode == "edit"
        full = self.mode == "full"
        private = full and not persistent_full
        if self.mode in ("ask", "edit") and _WINDOWS and self.call("windowsSandbox/readiness", None).get("status") != "ready":
            raise _Failure(_NOT_READY)
        if uid is not None:
            _thread(self.call("thread/read", {"threadId": uid, "includeTurns": False}), uid, cwd,
                    fork_source=fork_from_locked)
        if full:
            # The native list includes built-ins and resolves managed requirements
            # for this project. Missing or unapproved profiles are never retried.
            profiles = self.call("permissionProfile/list", {"cwd": str(cwd)})["data"]
            if not any(p["id"] == ":danger-full-access" and p["allowed"] is True for p in profiles):
                raise _Failure("Chính sách Codex không cho phép Full Access trong dự án này.")
        config = self.call("config/read", {"cwd": str(cwd), "includeLayers": False})["config"]
        options = dict(_POLICY, cwd=str(cwd), sandbox="workspace-write" if edit else "read-only",
                       config=_options(config, self.mode, artifact=self.artifact))
        if self.artifact:
            options["config"]["mcp_servers"][_ARTIFACT_SERVER] = _artifact_server(cwd)
        if full:
            options["sandbox"] = "danger-full-access"
        self.select(config)
        if "model" in self.selection:
            options["model"] = self.selection["model"]
        if "effort" in self.selection:
            options["config"]["model_reasoning_effort"] = self.selection["effort"]
        if self.mode == "plan":
            options["developerInstructions"] = "Plan only. Ask clarifying questions as needed. Do not execute changes."
        if self.mode == "ask":
            options["developerInstructions"] = (
                "Use apply_patch only for changes within the current workspace. Each patch requires user approval. "
                "Shell commands and network access are unavailable.")
        # One-off OTP access stays on a temporary fork. Only explicit host policy
        # can enable full access on the actual persistent conversation.
        if uid is None:
            result = self.call("thread/start", dict(options, ephemeral=private))
        elif private or fork_from_locked:
            result = self.call("thread/fork", dict(options, threadId=uid, ephemeral=private, excludeTurns=True))
        else:
            result = self.call("thread/resume", dict(options, threadId=uid, excludeTurns=True))
        sandbox = result["sandbox"]
        if full:
            self.policy = {"type": "dangerFullAccess"}
            if sandbox != self.policy:
                raise _Failure(_UNSAFE)
        elif edit:
            self.policy = dict(type="workspaceWrite", networkAccess=False, writableRoots=[],
                               excludeTmpdirEnvVar=True, excludeSlashTmp=True)
            if (sandbox.get("excludeTmpdirEnvVar") is not True or sandbox.get("excludeSlashTmp") is not True
                    or any(not _same(p, cwd) for p in sandbox.get("writableRoots", []))):
                raise _Failure(_UNSAFE)
        if (sandbox["type"] != self.policy["type"] or sandbox.get("networkAccess", False) is not False
                or not _same(result["cwd"], cwd) or any(result.get(k) != v for k, v in _POLICY.items())):
            raise _Failure(_UNSAFE)
        if self.options.get("model") and result.get("model") != self.options["model"]:
            raise _Failure(_MODEL)
        self.uid = _thread(result, uid, cwd, private=private, fork=fork_from_locked)
        if self.artifact or self.comment_only:
            _check_artifact_tools(self.call("mcpServerStatus/list", {
                "threadId": self.uid, "detail": "toolsAndAuthOnly", "limit": 100}), none=self.comment_only)
        if not private:
            self.emit("fork" if fork_from_locked else "session", self.uid)

    def chat(self, prompt, images):
        if self.stop.is_set():
            raise _Stopped
        self.seq += 1
        content = [{"type": "text", "text": prompt}] if prompt else []
        content.extend({"type": "image", "url": f"data:{mime};base64,{data}"} for mime, data in images)
        images.clear()
        self.send(id=self.seq, method="turn/start", params=dict(
            _POLICY, threadId=self.uid, input=content,
            sandboxPolicy=self.policy, **self.selection))
        del content
        deadline = time.monotonic() + 60
        answer = ""
        failure = None
        while True:
            try:
                msg = self.receive(deadline, starting=self.turn is None)
            except _Failure:
                if failure:
                    self.turn = None
                    raise _Failure(failure) from None
                raise
            method, p = msg.get("method"), msg.get("params", {})
            if msg.get("id") == self.seq or (method == "turn/started" and p.get("threadId") == self.uid):
                if "error" in msg:
                    raise _Failure(_diagnosis(msg["error"]))
                tid = (msg["result"] if "result" in msg else p)["turn"]["id"]
                if not tid or (self.turn and self.turn != tid):
                    raise _Failure(_BUSY)
                self.turn = tid
                deadline = time.monotonic() + 1800
                continue
            if not self.turn or p.get("threadId") != self.uid:
                continue
            if method == "turn/completed" and p["turn"]["id"] == self.turn:
                turn = p["turn"]
                self.turn = None
                if turn["status"] != "completed":
                    reason = _diagnosis(turn.get("error"))
                    raise _Failure(failure if failure and reason == _FAILED else reason)
                for item in turn.get("items", []):
                    self.item(item, True)
                    if (item.get("type") == "agentMessage" and item.get("phase") != "commentary"
                            and isinstance(item.get("text"), str)):
                        answer = item["text"]
                if answer:
                    self.emit("answer", answer)
                return
            if p.get("turnId") != self.turn:
                continue
            if method == "item/started":
                self.item(p["item"], False)
            elif method == "item/commandExecution/outputDelta" and p.get("itemId") in self.outputs:
                uid = p["itemId"]
                if isinstance(p.get("delta"), str):
                    self.outputs[uid] += p["delta"][:16000-len(self.outputs[uid])]
            elif method == "item/fileChange/patchUpdated":
                self.item(dict(type="fileChange", id=p["itemId"], changes=p.get("changes", [])), False)
            elif method == "turn/plan/updated":
                steps = p.get("plan") or []
                marks = {"completed": "✓", "inProgress": "→", "pending": "·"}
                text = "\n".join(marks.get(s.get("status"), "·") + " " + _short(s.get("step")) for s in steps)
                complete = all(s.get("status") == "completed" for s in steps)
                self.event("plan", "plan", "Kế hoạch", text, "done" if complete else "running")
            elif method == "turn/diff/updated":
                self.event("diff", "diff", "Thay đổi trong lượt", p.get("diff"), "done")
            elif method == "item/agentMessage/delta" and isinstance(p.get("delta"), str):
                self.emit("delta", p["delta"])
            elif method == "item/completed":
                item = p["item"]
                self.item(item, True)
                if item["type"] == "agentMessage" and item.get("phase") != "commentary":
                    if isinstance(item.get("text"), str):
                        answer = item["text"]
            elif method == "error" and not p.get("willRetry"):
                # Let the server persist its terminal error. Interrupting now can
                # replace the actual provider failure with "interrupted".
                failure = _diagnosis(p.get("error"))
                deadline = min(deadline, time.monotonic() + 3)

    def close(self):
        try:
            if self.turn:
                self.send(id=self.seq + 1, method="turn/interrupt", params={"threadId": self.uid, "turnId": self.turn})
            self.proc.stdin.close()
        except (OSError, ValueError):
            pass
        try:
            self.proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        self.reader.join(timeout=1)
        self.proc.stdout.close()


@contextmanager
def _server(executable, cwd, home, emit, stop, options, *, timeout=None, grant=None, session_id=None,
            artifact=False, comment_only=False):
    if options is not None and not isinstance(options, dict):
        raise _Failure(_UNSAFE)
    options = dict(options) if options is not None else None
    mode = (options or {}).get("permission", "read")
    if not isinstance(mode, str) or mode not in _DISABLED:
        raise _Failure(_UNSAFE)
    if artifact and mode not in ("edit", "full"):
        raise _Failure(_UNSAFE)
    if comment_only and (mode != "read" or not session_id or grant is not None or artifact):
        raise _Failure(_UNSAFE)
    if any(not isinstance((options or {}).get(k, ""), str) for k in ("model", "effort")):
        raise _Failure(_MODEL)
    try:
        cwd, home = cwd.resolve(), home.resolve()
        if mode == "full":
            from .full_access import require_grant
            require_grant(grant, "codex", cwd, session_id)
        sandbox = "workspace-write" if mode == "edit" else "read-only"
        args = [executable, "app-server", "--stdio", "-c", f'sandbox_mode="{sandbox}"',
                "-c", 'approval_policy="on-request"', "-c", 'approvals_reviewer="user"',
                "-c", 'web_search="disabled"', "-c", "notify=[]"]
        if _WINDOWS and mode in ("ask", "edit"):
            # Native process isolation for this invocation only. Never
            # provision Windows accounts or silently fall back on failure.
            args.extend(["-c", 'windows.sandbox="mxc"'])
        if mode == "edit":
            args.extend(["-c", "sandbox_workspace_write.exclude_slash_tmp=true",
                         "-c", "sandbox_workspace_write.exclude_tmpdir_env_var=true",
                         "-c", "sandbox_workspace_write.network_access=false",
                         "-c", "sandbox_workspace_write.writable_roots=[]"])
        if options is not None and not comment_only:
            args.extend(["--enable", "default_mode_request_user_input"])
        for feature in _disabled(mode, artifact):
            args.extend(["--disable", feature])
        env = dict(os.environ, CODEX_HOME=str(home))
        env.pop("CODEX_THREAD_ID", None)
        proc = subprocess.Popen(args, cwd=cwd, env=env, shell=False, stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        client = _Client(proc, emit, stop, options, artifact=artifact, comment_only=comment_only)
        client.cwd = cwd
        try:
            if timeout is not None:
                client.limit = time.monotonic() + timeout
            client.initialize(home)
            yield client
        finally:
            client.close()
    except _Failure:
        raise
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError, subprocess.SubprocessError):
        raise RuntimeError(_FAILED) from None


def catalog(executable, cwd, home):
    """Discover visible text models without starting or reading a conversation."""
    with _server(executable, cwd, home, lambda *_: None, threading.Event(), None, timeout=8) as client:
        return client.models()


def run(executable: str, cwd: Path, home: Path, session_id: str | None,
        prompt: str, emit, stop: threading.Event, *, options=None, grant=None, artifact=False,
        comment_only=False, persistent_full=False, fork_from_locked=False, images: tuple[bytes, ...] = ()) -> None:
    """One isolated stdio client. Raster input never requires file tools or extra permissions."""
    if stop.is_set():
        return
    if artifact:
        from .chat import _ARTIFACT_REQUEST
        if artifact is not True or not _ARTIFACT_REQUEST.match(prompt.strip()):
            raise _Failure(_UNSAFE)
    if comment_only and images:
        raise _Failure(_UNSAFE)
    # Never read this host-only decision from browser-supplied turn options.
    if type(persistent_full) is not bool or (persistent_full and (
            not isinstance(options, dict) or options.get("permission") != "full")):
        raise _Failure(_UNSAFE)
    if type(fork_from_locked) is not bool or (fork_from_locked and (not persistent_full or not session_id)):
        raise _Failure(_UNSAFE)
    encoded = encode_images(images)
    try:
        with _server(executable, cwd, home, emit, stop, options, grant=grant, session_id=session_id,
                     artifact=artifact, comment_only=comment_only) as client:
            try:
                client.connect(session_id, persistent_full=persistent_full, fork_from_locked=fork_from_locked)
            except _Failure as error:
                # Once turn/start is sent, the original may have accepted the
                # message. Only offer a fork for a failed initial connection.
                if persistent_full and session_id and not fork_from_locked and str(error) == _BUSY:
                    raise WriterBusy("Codex đang giữ quyền ghi phiên này ở ứng dụng khác. "
                                     "Đóng phiên ở đó hoặc tiếp tục ở nhánh mới. Chưa gửi tin nhắn.") from None
                raise
            client.chat(prompt, encoded)
    except _Stopped:
        return
