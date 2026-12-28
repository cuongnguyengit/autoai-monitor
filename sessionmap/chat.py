"""Opt-in, per-workspace chat. The archive and the browser never choose a command or a path."""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import threading
import time
from pathlib import Path
from . import chat_events, artifact_setup
from . import chat_uploads
from .chat_policy import workspace_grant
from .session_activity import session_busy
from .codex_chat import WriterBusy
from .full_access import FolderWindows, OtpError, OtpGate, UnlockWindows, otp_supported

from .conversation import history, _display
from .index import UUID

_ARTIFACT_REQUEST = re.compile(r"^[/\$]artifact(?:\s|$)", re.I)


def executables(account_launcher=False):
    # On Windows launch a native executable. Do not interpolate prompts into a .cmd wrapper.
    if os.name != "nt":
        return {name: shutil.which(name) for name in ("codex", "claude")}
    codex = shutil.which("codex.exe")
    wrapper = shutil.which("codex.cmd")
    if wrapper:
        base = Path(wrapper).parent / "node_modules" / "@openai" / "codex"
        for folder in (base / "node_modules" / "@openai", base.parent):
            native = next(folder.glob("codex-win32-*/vendor/*-windows-msvc/bin/codex.exe"), None)
            if native:
                codex = str(native)
                break
    return {"codex": codex, "claude": shutil.which("cc-account.exe" if account_launcher else "claude.exe")}


def _run(provider, *args, **kwargs):
    if provider == "codex":
        from .codex_chat import run
    else:
        from .claude_chat import run
    run(*args, **kwargs)


def _catalog(provider, *args):
    if provider == "codex":
        from .codex_chat import catalog
    else:
        from .claude_chat import catalog
    return catalog(*args)


class ChatError(Exception):
    pass


def _id(value):
    if not isinstance(value, str) or not re.fullmatch(UUID, value):
        raise ChatError("Mã phiên hoặc mã lượt không hợp lệ.")
    return value


class Chat:
    def __init__(self, store, *, account_launcher=False, runner=_run, catalog=_catalog, gate=None, full_access_default=False):
        if store.include_all:
            raise ValueError("Chỉ bật chat trong một project.")
        self.store, self.runner = store, runner
        # Set by the source launcher. No browser or relay request can enable this.
        self.full_access_default = full_access_default is True
        self.gate = gate if gate is not None else (OtpGate(store.root) if otp_supported() and runner is _run else None)
        self.unlocks = UnlockWindows(store.root)
        self.folders = FolderWindows(store.root)
        self.programs = executables(account_launcher)
        self.homes = {"codex": store.codex_home, "claude": store.projects.parent}
        # CC Auto can share projects across profiles via a directory junction.
        # Pin its destination at startup, keeping the CLI config home separate.
        self.claude_projects = store.projects.resolve()
        self.lock = threading.RLock()
        self.history_reads = {}
        self.jobs = {}
        self.seen = {}
        self.catalog = catalog
        self.catalogs = {}
        self.fetching = {}
        self.uploads = chat_uploads.UploadStore()

    def _models(self, provider):
        if provider not in ("claude", "codex") or not self.programs.get(provider):
            raise ChatError("CLI chưa sẵn sàng trên máy nguồn.")
        with self.lock:
            previous = self.catalogs.get(provider)
            if previous and previous[0] > time.monotonic():
                return previous[1]
            pending = self.fetching.get(provider)
            if not pending:
                pending = self.fetching[provider] = threading.Event()
                def fetch():
                    try:
                        models = self.catalog(provider, self.programs[provider],
                                              self.store.root.resolve(), self.homes[provider])
                        if models:
                            with self.lock:
                                self.catalogs[provider] = (time.monotonic()+180, models)
                    except Exception:
                        pass  # Never pass CLI diagnostics or profile details to the browser.
                    finally:
                        with self.lock:
                            self.fetching.pop(provider, None)
                            pending.set()
                threading.Thread(target=fetch, daemon=True).start()
        if not pending.wait(8):
            raise ChatError("Máy nguồn đang tải danh sách model. Hãy thử lại sau vài giây.")
        with self.lock:
            result = self.catalogs.get(provider)
            if result and result[0] > time.monotonic():
                return result[1]
        raise ChatError("Không lấy được danh sách model từ CLI. Bạn vẫn có thể dùng mặc định.")

    def _options(self, provider, data):
        if not isinstance(data, dict) or set(data) - {"model", "permission", "effort"}:
            raise ChatError("Tùy chọn lượt chat không hợp lệ.")
        model, effort, mode = data.get("model", ""), data.get("effort", ""), data.get("permission", "read")
        if (not all(isinstance(t, str) and len(t) < 200 for t in (model, effort, mode))
                or mode not in ("read", "plan", "ask", "edit", "full")):
            raise ChatError("Model, mức suy luận hoặc quyền không hợp lệ.")
        if model or effort:
            item = next((m for m in self._models(provider) if
                         (m["id"] == model if model else m.get("default"))), None)
            if not item or (effort and effort not in item["efforts"]):
                raise ChatError("Model hoặc mức suy luận không có trong danh sách của CLI.")
        return dict(model=model, effort=effort, permission=mode)

    @staticmethod
    def _unchanged(version):
        try:
            for path, (_, size, modified) in version:
                current = path.stat()
                if (current.st_size, current.st_mtime_ns) != (size, modified):
                    return False
        except OSError:
            return False
        return True

    def _valid_transcript(self, provider, uid, path):
        if path.is_symlink() or not path.is_file():
            return False
        if provider == "claude":
            # Only projects/<project>/<session>.jsonl can be resumed. A second
            # redirect beneath the configured projects root is not a project.
            return (path.parent.parent == self.store.projects
                    and path.resolve() == self.claude_projects / path.parent.name / f"{uid}.jsonl")
        return path.resolve().is_relative_to(self.homes[provider].resolve())

    def _source(self, uid, *, sending=False, strict_cwd=False):
        if hasattr(self.store, "chat_source"):
            source = self.store.chat_source(uid, sending=sending)
        else:
            source = self.store.chat_sources.get(uid)
            if sending or not source or not self._unchanged(source[2]):
                self.store.refresh()
                source = self.store.chat_sources.get(uid)
        if not source:
            raise ChatError("Không có hội thoại gốc trong project trên máy nguồn.")
        paths, cwd, version, provider, status = source
        original = Path(cwd)
        cwd = original.resolve()
        root = self.store.root.resolve()
        if not cwd.is_relative_to(root) or not cwd.is_dir() or (strict_cwd and original.absolute() != cwd):
            raise ChatError("Thư mục làm việc của phiên đã di chuyển hoặc nằm ngoài project.")
        if not paths or not all(self._valid_transcript(provider, uid, p) for p in paths):
            raise ChatError("Không tìm thấy lịch sử phiên trong thư mục đã cấu hình trên máy nguồn.")
        revision = hashlib.sha256(repr(version).encode()).hexdigest()[:24]
        reason = ""
        if status == "open" and session_busy(provider, uid, version, self.homes[provider]):
            reason = "Phiên vừa có hoạt động hoặc CLI vẫn đang xử lý. Monitor sẽ tự kiểm tra lại."
        elif provider == "codex" and any(p.is_relative_to(self.homes[provider] / "archived_sessions") for p in paths):
            reason = "Phiên đã lưu trữ. Hãy mở lại trong Codex trước khi gửi."
        elif not self.programs[provider]:
            reason = "Máy nguồn chưa tìm thấy CLI cho phiên này."
        return provider, paths, cwd, revision, reason

    @staticmethod
    def _view(job, updates=None):
        result = {k: job[k] for k in ("requestId", "provider", "session", "state", "tool", "error")}
        # Progress payloads can be elided on poll or evicted from the bounded event log.
        if job.get("toolStarted"):
            result["toolStarted"] = True
        if job.get("canFork"):
            result["canFork"] = True
        if job.get("forkedFrom"):
            result["forkedFrom"] = job["forkedFrom"]
        result["text"] = _display(job["text"])
        result["prompt"] = _display(job["prompt"])
        if job.get("uploads"):
            result["uploads"] = job["uploads"]
        result.update(options=job["options"], request=job["request"], updates=job["updates"])
        if updates != job["updates"]:
            result["events"] = list(job["events"].values())
        return result

    def _request(self, job, raw):
        try:
            pending = chat_events.request_details(raw, job["options"]["permission"])
        except (ValueError, KeyError, TypeError):
            with self.lock:
                chat_events.record(job, dict(kind="notice", status="error",
                    title="Đã từ chối vì không thể hiển thị đầy đủ nội dung hoặc quyền chưa phù hợp."))
            return chat_events.DENY.copy()
        with self.lock:
            if job["stop"].is_set() or job["request"]:
                return chat_events.DENY.copy()
            wake = job["wake"] = threading.Event()
            job["request"], job["reply"] = pending, None
            job["tool"] = "Chờ bạn trả lời" if pending["kind"] == "question" else "Chờ bạn duyệt"
        deadline = time.monotonic()+300
        while not job["stop"].is_set() and time.monotonic() < deadline and not wake.wait(.2):
            pass
        with self.lock:
            reply = job["reply"] if not job["stop"].is_set() else None
            job["request"] = job["reply"] = job["wake"] = None
            job["tool"] = "Đang tiếp tục"
            status = ("Đã trả lời" if pending["kind"] == "question" else "Đã duyệt một lần")
            if not reply or reply["decision"] != "allow":
                status = "Đã từ chối" if reply else "Đã hủy hoặc hết giờ"
            chat_events.record(job, dict(kind=pending["kind"], title=status+" · "+pending["title"]))
            return reply or chat_events.DENY.copy()

    def _active(self, uid):
        return next((j for j in self.jobs.values()
                     if uid and j["session"] == uid and not j["finished"]), None)

    def _unlock_full(self, req):
        fields = {"action", "provider", "id", "otp", "unlockHours", "_unlockOrigin", "_unlockCookie"}
        if set(req) - fields or "id" not in req:
            raise ChatError("Yêu cầu mở quyền toàn phần không hợp lệ.")
        provider, uid = req.get("provider"), req["id"]
        if provider not in ("codex", "claude") or not self.programs.get(provider):
            raise ChatError("CLI chưa sẵn sàng trên máy nguồn.")
        if uid is None:
            cwd = self.store.root.resolve()
        else:
            actual, _, cwd, _, reason = self._source(_id(uid), sending=True, strict_cwd=True)
            if actual != provider:
                raise ChatError("Phiên không thuộc Agent đã chọn.")
            if reason:
                raise ChatError(reason)
        with self.lock:
            if self._active(uid):
                raise ChatError("Phiên đang trả lời. Hãy đợi hoặc dừng lượt đang chạy.")
            return self.unlocks.issue(self.gate, req, cwd)

    def _previous_send(self, rid, req):
        previous = self.jobs.get(rid)
        if not previous and rid not in self.seen:
            return None
        options = req.get("options")
        # Ordinary sends are idempotent. A duplicate must never mint another
        # authorization or return an earlier privileged turn to a new request.
        if (previous and previous["options"]["permission"] != "full"
                and not (isinstance(options, dict) and options.get("permission") == "full")
                and not {"otp", "unlockHours", "useUnlock"}.intersection(req)):
            return {"job": self._view(previous)}
        raise ChatError("Tin nhắn đã gửi. Mở lại phiên để kiểm tra.")

    def _history_page(self, uid, before, revision):
        provider, paths, cwd, rev, reason = self._source(uid)
        data = {"session": uid, "provider": provider, "revision": rev, "reason": reason,
                "filePreview": True, "uploads": True, "controls": True, "fullAccessDefault": self.full_access_default,
                "artifacts": cwd == self.store.root.resolve() and artifact_setup.installed(cwd)}
        if before or revision != rev:
            data.update(history(provider, list(paths), before=before, limit=36))
        return data

    def _load_history(self, key):
        # The phone relay is serial. Never hold it open for a cold multi-GB scan.
        # Coalesce retries and discard an abandoned page shortly after completion.
        def read():
            try:
                result = self._history_page(*key)
            except ChatError as exc:
                result = {"error": str(exc)}
            except Exception:
                result = {"error": "Chưa đọc được lịch sử. Thử tải lại phiên."}
            with self.lock:
                if self.history_reads.get(key) is entry:
                    entry["page"] = result
                    if entry.get("waiting"):
                        timer = entry["timer"] = threading.Timer(15, expire)
                        timer.daemon = True
                        timer.start()
                    done.set()

        def expire():
            with self.lock:
                if self.history_reads.get(key) is entry:
                    self.history_reads.pop(key)

        with self.lock:
            entry = self.history_reads.get(key)
            if entry is None:
                if len(self.history_reads) >= 2:
                    # A completed, unclaimed page must not block another session.
                    finished = next((k for k, v in self.history_reads.items() if v["done"].is_set()), None)
                    if finished is None:
                        return None
                    self.history_reads.pop(finished)
                done = threading.Event()
                entry = self.history_reads[key] = {"done": done}
                threading.Thread(target=read, name="monitor-history", daemon=True).start()
            else:
                done = entry["done"]
        if not done.wait(.35):
            with self.lock:
                if not done.is_set():
                    entry["waiting"] = True
                    return None
        with self.lock:
            if self.history_reads.get(key) is entry:
                self.history_reads.pop(key)
                if "timer" in entry:
                    entry["timer"].cancel()
        return entry["page"].copy()

    def dispatch(self, req):
        try:
            if not isinstance(req, dict):
                raise ChatError("Yêu cầu không hợp lệ.")
            return self._dispatch(req)
        except (ChatError, OtpError, chat_uploads.UploadError) as exc:
            return {"error": str(exc)}
        except Exception:
            return {"error": "Máy nguồn chưa thể xử lý yêu cầu này."}

    def _dispatch(self, req):
        action = req.get("action")
        if action in ("artifacts", "artifactRead", "artifactSave"):
            from .artifact_library import dispatch
            return dispatch(self.store.root, req)
        if action in chat_uploads.ACTIONS:
            return self.uploads.dispatch(req)
        if action == "projects":
            return self.store.edit_projects(req)
        if action == "unlockFull":
            return self._unlock_full(req)
        now = time.monotonic()
        with self.lock:
            self.jobs = {k: j for k, j in self.jobs.items() if not j["finished"] or now-j["finished"] < 900}
            self.seen = {k: t for k, t in self.seen.items() if now-t < 86400}
            if action == "otpStatus":
                configured = bool(self.gate and self.gate.configured())
                status = {"available": self.gate is not None, "configured": configured}
                if self.full_access_default:
                    status["fullAccessDefault"] = True
                if "_unlockOrigin" in req:
                    status.update(self.unlocks.status(req) if configured else {"unlockSeconds": 0})
                return status
            if action == "revokeUnlock":
                self.unlocks.revoke(req.get("_unlockOrigin"), req.get("_unlockCookie"))
                return {"unlockSeconds": 0}
            if action == "folderStatus":
                return self.folders.status(req, self.gate)
            if action == "lockFolder":
                self.folders.revoke(req.get("_unlockOrigin"), req.get("_unlockFolderCookie"))
                return {"folderSeconds": 0}
            if action == "info":
                return {"filePreview": True, "uploads": True, "controls": True, "fullAccessDefault": self.full_access_default,
                        "artifacts": artifact_setup.installed(self.store.root),
                        "providers": [k for k, path in self.programs.items() if path],
                        "running": [{k:j[k] for k in ("requestId", "session", "provider")}
                                    for j in self.jobs.values() if not j["finished"]]}
            if action == "agents":
                parent = _id(req.get("parent"))
                return {"agents": [dict(session=j["session"], provider=j["provider"], requestId=j["requestId"],
                        state=j["state"], title=_display(j["prompt"])[:120], text=_display(j["text"]),
                        error=j["error"], tool=j["tool"], waiting=bool(j["request"]))
                        for j in list(self.jobs.values())[::-1] if j["parent"] == parent][:12]}
            if action in ("poll", "stop", "respond"):
                job = self.jobs.get(_id(req.get("requestId")))
                if not job:
                    raise ChatError("Lượt đã hết hạn. Mở lại cuộc trò chuyện để xem lịch sử.")
                if action == "respond":
                    if (not job["request"] or job["request"]["id"] != _id(req.get("id"))
                            or job["reply"] or job["finished"] or job["stop"].is_set()):
                        raise ChatError("Yêu cầu này đã được xử lý hoặc hết hạn.")
                    try:
                        job["reply"] = chat_events.response(job["request"], req)
                    except ValueError:
                        raise ChatError("Hãy kiểm tra lại câu trả lời.") from None
                    job["request"] = None
                    job["wake"].set()
                    return {"accepted": True}
                if action == "stop" and not job["finished"]:
                    job["state"] = "stopping"
                    job["stop"].set()
                    job["request"] = None
                    if job["wake"]:
                        job["wake"].set()
                return {"job": self._view(job, req.get("updates"))}
        if action == "catalog":
            return {"models": self._models(req.get("provider"))}
        if action == "image":
            try:
                if "requestId" in req:
                    with self.lock:
                        job = self.jobs.get(_id(req["requestId"]))
                        ref = job and job["images"].get(req.get("eventId"))
                    if not ref:
                        raise ChatError("Ảnh đã hết hạn. Hãy mở tệp trong project.")
                    return chat_events.image(*ref)
                return chat_events.image(self.store.root, req.get("path"))
            except ValueError as error:
                raise ChatError(str(error)) from None
        if action in ("document", "unlockFolder"):
            from .chat_documents import FolderLocked, challenge, document
            session = req.get("session")
            cwd = self._source(_id(session), strict_cwd=True)[2] if session is not None else None
            with self.lock:
                active = self.folders.status(req, self.gate)
            target = dict(cwd=cwd, base=req.get("base"), folder=active.get("folder"))
            try:
                if action == "unlockFolder":
                    pending = challenge(self.store.root, req.get("path"), **target)
                    with self.lock:
                        issued = self.folders.issue(self.gate, req, pending.folder)
                    return dict(issued, path=pending.name)
                result = document(self.store.root, req.get("path"), **target, page=req.get("page", 1),
                                  width=req.get("width", 1200), revision=req.get("revision"))
                if "folder" in result:
                    with self.lock:
                        active = self.folders.status(req, self.gate)
                    if active.get("folder") != result["folder"]:
                        raise FolderLocked(result["path"])
                    result.update(active)
                return result
            except FolderLocked as error:
                if action != "document" or "_unlockOrigin" not in req:
                    raise ChatError(str(error)) from None
                return {"error": str(error), "folderChallenge": {
                    "folder": error.folder, "configured": bool(self.gate and self.gate.configured())}}
            except ValueError as error:
                raise ChatError(str(error)) from None
        if action == "preview":
            from .chat_files import preview
            try:
                return preview(self.store.root, req.get("path"))
            except ValueError as error:
                raise ChatError(str(error)) from None
        if action == "files":
            from .chat_files import search
            query = req.get("query", "")
            try:
                return {"files": search(self.store.root, query)}
            except ValueError as error:
                raise ChatError(str(error)) from None
        if action == "activities":
            from .chat_history_events import activities
            uid = _id(req.get("id"))
            start, end = req.get("start"), req.get("end")
            if type(start) is not int or type(end) is not int or not 0 < start < end < 10**15:
                raise ChatError("Khoảng thời gian không hợp lệ.")
            provider, paths, *_ = self._source(uid)
            return {"events": activities(provider, paths, start, end)}
        if action == "history":
            uid = _id(req.get("id"))
            before = req.get("before")
            if before is not None and (type(before) is not int or before <= 0):
                raise ChatError("Trang hội thoại không hợp lệ.")
            rev = req.get("revision")
            key = (uid, before, rev if isinstance(rev, str) and len(rev) == 24 else None)
            data = self._load_history(key) if req.get("asyncHistory") is True else self._history_page(*key)
            if data is None:
                return {"historyLoading": True}
            if "error" in data:
                return data
            with self.lock:
                job = self._active(uid)
                data["job"] = self._view(job) if job else None
                if not before and "messages" in data:
                    last = next((j for j in reversed(self.jobs.values()) if j["session"] == uid and j["finished"]
                                 and j["events"]), None)
                    if last:
                        data["recent"] = dict(events=list(last["events"].values()), requestId=last["requestId"],
                                              options=last["options"])
            return data
        if action != "send":
            raise ChatError("Thao tác không được hỗ trợ.")
        if {"fullAccessDefault", "full_access_default", "persistent_full", "fork_from_locked"}.intersection(req):
            raise ChatError("Chỉ máy nguồn được đặt chính sách quyền của Chat.")
        rid = _id(req.get("requestId"))
        prompt, uid, provider = req.get("text"), req.get("id"), req.get("provider")
        if req.get("uploads") and (prompt is None or isinstance(prompt, str) and not prompt.strip()):
            prompt = "Hãy đọc và mô tả các tệp đính kèm."
        if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 12000 or "\0" in prompt:
            raise ChatError("Nhập tin nhắn từ 1 đến 12.000 ký tự.")
        prompt.encode("utf8")
        with self.lock:
            if previous := self._previous_send(rid, req):
                return previous
        if uid is not None:
            raw_options = req.get("options")
            strict = self.full_access_default and isinstance(raw_options, dict) and raw_options.get("permission") == "full"
            actual, _, cwd, rev, reason = self._source(_id(uid), sending=True, strict_cwd=strict)
            if actual != provider or req.get("revision") != rev:
                raise ChatError("Hội thoại đã thay đổi. Tải lại tin nhắn trước khi gửi.")
            if reason:
                raise ChatError(reason)
        else:
            cwd = self.store.root.resolve()
        if provider not in ("codex", "claude") or not self.programs[provider]:
            raise ChatError("CLI chưa sẵn sàng trên máy nguồn.")
        options = self._options(provider, req.get("options", {}))
        parent = req.get("parent")
        if parent is not None:
            if uid is not None or options["permission"] != "read":
                raise ChatError("Agent phụ chỉ nhận nhiệm vụ mới ở chế độ chỉ đọc.")
            self._source(_id(parent))
        artifact = bool(_ARTIFACT_REQUEST.match(prompt.strip()))
        if artifact:
            if cwd != self.store.root.resolve() or not artifact_setup.installed(cwd):
                raise ChatError("Hãy chạy --setup-artifacts và mở phiên tại gốc dự án.")
            if options["permission"] not in ("edit", "full"):
                raise ChatError("Để chỉnh artifact, hãy chọn quyền Cho sửa.")
        attachment = ""
        if req.get("files"):
            from .chat_files import context
            try:
                attachment = context(self.store.root, req["files"])
            except ValueError as error:
                raise ChatError(str(error)) from None
        with self.lock:
            if previous := self._previous_send(rid, req):
                return previous
            if self._active(uid):
                raise ChatError("Phiên đang trả lời. Hãy đợi hoặc dừng lượt đang chạy.")
            if sum(not j["finished"] for j in self.jobs.values()) >= 3:
                raise ChatError("Đang có ba lượt chạy. Hãy đợi một lượt hoàn tất.")
            grant, unlock, original = None, {}, None
            if "forkFromLocked" in req or "forkRequestId" in req:
                original = self.jobs.get(_id(req.get("forkRequestId")))
                if (not self.full_access_default or req.get("forkFromLocked") is not True
                        or provider != "codex" or not uid or options["permission"] != "full"
                        or not original or not original.get("canFork") or original["state"] != "error"
                        or original["session"] != uid or original["provider"] != provider
                        or original["options"] != options or original["prompt"] != prompt.strip()
                        or original["revision"] != rev):
                    raise ChatError("Không thể tạo nhánh từ lượt này. Hãy mở lại phiên và kiểm tra lịch sử.")
            incoming = self.uploads.claim(req, rid)
            try:
                if options["permission"] == "full":
                    if self.full_access_default:
                        if {"otp", "unlockHours", "useUnlock"}.intersection(req):
                            raise ChatError("Chính sách Chat đã thay đổi. Tải lại giao diện trước khi gửi.")
                        grant = workspace_grant(self.store.root, provider, cwd, uid)
                    else:
                        if not self.gate:
                            raise ChatError("Máy nguồn chưa hỗ trợ xác nhận OTP.")
                        grant, unlock = self.unlocks.authorize(self.gate, req, provider, cwd, uid)
                elif {"otp", "unlockHours", "useUnlock"}.intersection(req):
                    raise ChatError("OTP chỉ dùng cho một lượt toàn quyền.")
            except Exception:
                self.uploads.finish(rid, False)
                raise
            job = dict(requestId=rid, provider=provider, session=uid, prompt=prompt.strip(), text="",
                       uploads=incoming.metadata,
                       options=options, explicit="options" in req, request=None, reply=None, wake=None,
                       events={}, images={}, updates=0, parent=parent,
                       state="running", stop=threading.Event(), finished=0, tool="Đang kết nối", error="")
            job["revision"] = req.get("revision")
            job["forkPending"] = original is not None
            if original:
                original["canFork"] = False
            self.jobs[rid], self.seen[rid] = job, now
            try:
                threading.Thread(target=self._work, args=(job, cwd, incoming.context + attachment, grant,
                                                          incoming.images), daemon=True).start()
            except RuntimeError:
                self.jobs.pop(rid, None)
                if original:
                    original["canFork"] = True
                self.uploads.finish(rid, False)
                if unlock:
                    self.unlocks.revoke(req["_unlockOrigin"], unlock["_unlockCookie"])
                raise ChatError("Không thể bắt đầu lượt chat trên máy nguồn.") from None
            return {"job": self._view(job), **unlock}

    def _work(self, job, cwd, attachment, grant=None, pictures=()):
        provider = job["provider"]
        stop = job["stop"]

        def emit(kind, text):
            if kind == "request":
                return self._request(job, text)
            with self.lock:
                if kind == "fork":
                    if (not job.get("forkPending") or provider != "codex" or not job["session"]
                            or not re.fullmatch(UUID, text) or text == job["session"] or self._active(text)):
                        raise RuntimeError("Không xác nhận được nhánh Codex mới.")
                    job["forkedFrom"], job["session"] = job["session"], text
                    job["forkPending"] = False
                elif kind == "session":
                    if job.get("forkPending") or not re.fullmatch(UUID, text) or job["session"] not in (None, text):
                        raise RuntimeError("CLI đã trả về một phiên khác. Đã dừng.")
                    job["session"] = text
                elif kind == "tool":
                    job["tool"] = _display(text)[:120]
                elif kind in ("event", "image"):
                    if kind == "image":
                        path = Path(text["path"])
                        root = self.store.root.resolve()
                        if not path.is_absolute():
                            path = cwd / path
                        if not path.is_relative_to(root) and provider == "codex" and job["session"]:
                            root = self.homes[provider].resolve()
                            if not path.is_relative_to(root / "generated_images" / job["session"]):
                                return
                        if not path.is_relative_to(root) or ".." in path.parts or len(job["images"]) >= 20:
                            return
                        key = _display(str(text.get("id") or ""))[:160]
                        if not key:
                            return
                        job["images"][key] = (root, path.relative_to(root).as_posix())
                        text = dict(text, id=key, kind="image", detail=path.name)
                    if isinstance(text, dict) and text.get("kind") in ("command", "diff", "tool", "agent", "image"):
                        job["toolStarted"] = True
                    chat_events.record(job, text)
                elif kind in ("delta", "answer"):
                    job["text"] = ((job["text"] if kind == "delta" else "") + text)[:65000]
                    job["tool"] = "Đang trả lời"

        timeout = threading.Timer(900, stop.set)
        timeout.daemon = True
        timeout.start()
        error = ""
        try:
            prompt = job["prompt"]
            kwargs = {"options": job["options"]} if job["explicit"] or self.runner is _run else {}
            if pictures:
                kwargs["images"] = pictures
            if grant is not None:
                kwargs["grant"] = grant
                if provider == "codex" and self.full_access_default:
                    kwargs["persistent_full"] = True
                    if job.get("forkPending"):
                        kwargs["fork_from_locked"] = True
            if _ARTIFACT_REQUEST.match(prompt):
                # Only a literal user command enables the project integration.
                # Never read a guide from the untrusted working directory.
                attachment = artifact_setup.resource("artifact/SKILL.md").decode() + "\n" + attachment
                if provider == "codex":
                    kwargs["artifact"] = True
                else:
                    attachment += "\nClaude trong Monitor dùng safe mode. Dùng scripts/call.mjs như trên và giữ duyệt lệnh.\n"
            if attachment:
                prompt += "\n\n<autoai_read_only_files>\n" + attachment + "\n</autoai_read_only_files>"
            self.runner(provider, self.programs[provider], cwd, self.homes[provider], job["session"],
                        prompt, emit, stop, **kwargs)
            ephemeral = provider == "codex" and job["options"]["permission"] == "full" and not self.full_access_default
            if (not job["session"] and not ephemeral) or not job["text"].strip():
                error = "CLI chưa trả về câu trả lời. Hãy kiểm tra đăng nhập trên máy nguồn."
        except WriterBusy as exc:
            error = _display(str(exc))[:350]
            with self.lock:
                job["canFork"] = bool(self.full_access_default and provider == "codex" and job["session"]
                                      and job["options"]["permission"] == "full" and not job.get("forkPending")
                                      and not job.get("forkedFrom") and not job["text"] and not stop.is_set())
        except RuntimeError as exc:
            error = _display(str(exc))[:350]
        except Exception:
            error = "Không mở được Agent. Kiểm tra CLI trên máy nguồn."
        finally:
            timeout.cancel()
            with self.lock:
                self.uploads.finish(job["requestId"], not error and not stop.is_set())
                job.update(state="stopped" if stop.is_set() else "error" if error else "done",
                           error="" if stop.is_set() else error, tool="", finished=time.monotonic())

    def close(self):
        self.uploads.close()
        with self.lock:
            self.history_reads.clear()
        with self.lock:
            for read in self.history_reads.values():
                if "timer" in read:
                    read["timer"].cancel()
            self.history_reads.clear()
            self.unlocks.clear()
            self.folders.clear()
            for job in self.jobs.values():
                job["stop"].set()
