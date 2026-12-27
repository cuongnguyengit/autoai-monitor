"""Discover local transcripts and refresh only files whose size or mtime changed."""
from __future__ import annotations

import json
import re
import time
from collections import defaultdict
from pathlib import Path
from threading import Lock, Thread

from . import claude, codex, codex_titles
from .common import clean_title, safe, timestamp
from .index import UUID, build, in_scope, normalize
from .projects import ProjectBook
from .project_hints import guess_project, known_projects


def _project_key(path, case_sensitive):
    value = str(path).replace("\\", "/")
    if value[:8].lower() == "//?/unc/":
        value = "//" + value[8:]
    key = re.sub(r"[^a-zA-Z0-9]", "-", value.removeprefix("//?/"))
    return key if case_sensitive else key.lower()


def _claude_cwd(path):
    """Read only the first working directory, without parsing the whole transcript."""
    with path.open("rb") as stream:
        for line in stream:
            if b'"cwd"' not in line:
                continue
            try:
                row = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if (isinstance(row, dict) and row.get("type") in ("user", "assistant")
                    and isinstance(row.get("cwd"), str) and row["cwd"]):
                return row["cwd"]
    return None


def _stamp(path, provider):
    stat = path.stat()
    return provider, stat.st_size, stat.st_mtime_ns


def _claude_status(path, size, uid, root):
    """Only accept a main conversation with a verified initial working directory."""
    limit = 1024 * 1024
    if size <= 2 * limit:
        raw = claude.parse(path, root=root)
        if (raw and raw["turns"] and not raw.get("parent") and not raw.get("orphan")
                and in_scope(raw["cwd"], root)):
            return raw["cwd"], raw["turns"][-1]["status"]
        return None

    def messages(lines):
        for line in lines:
            if line.startswith(claude._IGNORE):
                continue
            try:
                row = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if (isinstance(row, dict) and row.get("type") in ("assistant", "user")
                    and timestamp(row.get("timestamp")) is not None):
                yield row

    with path.open("rb") as stream:
        # A huge tool result or compact summary may span a read boundary.
        # Never treat a partial record or a sidechain as proof of ownership.
        prefix = stream.read(limit).split(b"\n")[:-1]
        cwd = None
        for row in messages(prefix):
            if cwd is None and isinstance(row.get("cwd"), str) and row["cwd"]:
                cwd = row["cwd"]
                if not in_scope(cwd, root):
                    return None
            if (cwd and row.get("sessionId", uid) == uid and not row.get("isSidechain")
                    and not row.get("agentId") and isinstance(row.get("message"), dict)):
                break
        else:
            return None
        stream.seek(size - limit)
        suffix = stream.read(limit).split(b"\n")[1:]
    for row in messages(reversed(suffix)):
        msg = row.get("message")
        if (not isinstance(msg, dict) or row.get("isSidechain") or row.get("agentId")
                or row.get("sessionId", uid) != uid):
            continue
        if row["type"] == "user":
            if any(row.get(key) for key in ("isMeta", "isCompactSummary", "sourceToolAssistantUUID", "queueTranscriptOnly")):
                continue
            return cwd, "open"
        if row.get("isApiErrorMessage") or msg.get("model") == "<synthetic>" or msg.get("stop_reason") == "refusal":
            return cwd, "error"
        stop = msg.get("stop_reason")
        return cwd, "done" if stop and stop not in ("tool_use", "pause_turn") else "open"
    return cwd, "open"


def _codex_status(version, uid):
    """Read a bounded tail, not every tool result in a multi-GB rollout.

    A truncated marker, inherited history or ambiguous tail is treated as
    unfinished until the authoritative dashboard parser catches up.
    """
    budget = 1024 * 1024
    for path, (_, size, _) in reversed(version):
        with path.open("rb") as stream:
            offset = max(0, size - budget)
            stream.seek(offset)
            buf = stream.read(budget)
        budget -= len(buf)
        rows = buf.splitlines()
        if offset:
            rows = rows[1:]
        for line in reversed(rows):
            if not any(tag in line for tag in (b'"task_started"', b'"task_complete"', b'"turn_aborted"',
                                                b'"turn_context"', b'"function_call"', b'"custom_tool_call"')):
                continue
            try:
                row = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if not isinstance(row, dict) or timestamp(row.get("timestamp")) is None:
                continue
            payload = row.get("payload")
            if not isinstance(payload, dict) or payload.get("thread_id") not in (None, "", uid):
                continue
            kind = row.get("type")
            if kind in ("event_msg", "response_item"):
                kind = payload.get("type")
            if kind == "turn_aborted":
                return "aborted"
            if kind == "task_complete":
                return "error" if payload.get("error") else "done"
            if kind in ("task_started", "turn_context", "function_call", "custom_tool_call"):
                return "open"
        if not budget:
            break
    # A header on its own cannot establish a conversation. A truncated
    # large body may hide a turn and is handled conservatively as open.
    return "open" if not budget else None


class Store:
    def __init__(self, root: Path, codex_home: Path, claude_home: Path, include_all=False):
        self.root, self.include_all = root, include_all
        self.codex_home, self.projects = codex_home, claude_home / "projects"
        self.case_sensitive = str(root).startswith("/") and not str(root).startswith("//")
        self.project = _project_key(root, self.case_sensitive)
        self.cache, self.headers = {}, {}
        self.book = ProjectBook(root)
        self.automatic, self.known = {}, []
        self.project_data = None
        self.chat_sources = {}
        self._published = ({}, frozenset())
        self._direct = {}
        self._start_lock = Lock()
        self._scan = None
        self._last_start = -1.0
        self.lock = Lock()
        self.signature = None
        self.sessions, self.traces = [], {}
        self.revision = 0
        self.failed = 0
        self._overview = (self.sessions, self.revision, self.failed, self.project_data)

    def _files(self):
        for folder in ("sessions", "archived_sessions"):
            for path in (self.codex_home / folder).rglob("*.jsonl"):
                yield path, "codex"
        for path in self.projects.glob("*/*.jsonl"):
            yield path, "claude"
        for path in self.projects.glob("*/*/subagents/agent-*.jsonl"):
            yield path, "claude"

    def _header(self, path, provider):
        if provider == "codex":
            with path.open("rb") as f:
                meta = json.loads(f.readline())["payload"]
            source = meta.get("source")
            spawn = (source.get("subagent") or source.get("subAgent")) if isinstance(source, dict) else None
            spawn = spawn.get("thread_spawn") if isinstance(spawn, dict) else None
            parent = meta.get("parent_thread_id") or (spawn or {}).get("parent_thread_id")
            return safe(meta["id"]), safe(parent), in_scope(meta.get("cwd"), self.root)
        child = path.parent.name == "subagents"
        folder = path.parents[2] if child else path.parent
        key = _project_key(folder.name, self.case_sensitive)
        scoped = self.include_all or key == self.project
        # Claude can group a package under its parent repository. Its lossy
        # directory encoding also makes a sibling look like a nested folder.
        if not scoped and (key.startswith(self.project.rstrip("-") + "-")
                           or self.project.startswith(key.rstrip("-") + "-")):
            scoped = in_scope(_claude_cwd(path), self.root)
        return safe(path.stem), path.parents[1].name if child else None, scoped

    def _chat_parts(self, uid):
        """Rediscover moved, rotated and archived parts without the graph lock."""
        found, headers = {}, self.headers
        codex_root = self.codex_home.resolve()
        for folder in ("sessions", "archived_sessions"):
            for path in (self.codex_home / folder).rglob("*.jsonl"):
                # Standard rollout names contain their thread ID. Older and
                # imported names need a header lookup, cached by file stamp.
                suffix = path.stem[-36:]
                if suffix != uid and re.fullmatch(UUID, suffix):
                    continue
                if path.is_symlink() or not path.is_file():
                    continue
                stamp = _stamp(path, "codex")
                cached = headers.get(path)
                if cached and cached[0] == stamp and cached[1][0] != uid:
                    continue
                if not path.resolve().is_relative_to(codex_root):
                    continue
                try:
                    with path.open("rb") as stream:
                        meta = codex._header(stream)
                except (ValueError, RecursionError):
                    continue
                if meta.get("id") != uid:
                    continue
                source = meta.get("source")
                if (meta.get("parent_thread_id") or meta.get("subagent_history_start_ordinal")
                        or isinstance(source, dict) and
                        (source.get("subagent") is not None or source.get("subAgent") is not None)
                        or not in_scope(meta.get("cwd"), self.root)):
                    return None
                prior = found.get(path.name)
                if not prior or prior[1][2] <= stamp[2]:
                    found[path.name] = (path, stamp, meta["cwd"])
        for path in self.projects.glob(f"*/{uid}.jsonl"):
            key = _project_key(path.parent.name, self.case_sensitive)
            if (path.is_symlink() or not path.is_file()
                    or path.resolve() != self.projects.resolve() / path.parent.name / f"{uid}.jsonl"
                    or not (key == self.project or key.startswith(self.project.rstrip("-") + "-")
                            or self.project.startswith(key.rstrip("-") + "-")) or found):
                return None
            found[path.name] = (path, _stamp(path, "claude"), None)
        if not found:
            return None
        parts = [found[name] for name in sorted(found)]
        return tuple((path, stamp) for path, stamp, _ in parts), parts[0][2]

    def chat_source(self, uid, *, sending=False):
        """Resolve one transcript independently from a concurrent dashboard scan."""
        if self.include_all or not isinstance(uid, str) or not re.fullmatch(UUID, uid):
            return None
        for attempt in range(2):
            published = self._published
            sources, excluded = published
            if uid in excluded:
                return None
            snapshot, direct = sources.get(uid), self._direct.get(uid)
            try:
                if not sending and not attempt:
                    cached = direct or snapshot
                    if (cached and all(_stamp(p, v[0]) == v for p, v in cached[2])
                            and self._published is published):
                        return cached
                located = self._chat_parts(uid)
                if not located:
                    return None
                version, cwd = located
                paths = tuple(p for p, _ in version)
                provider = version[0][1][0]
                value = next((c for c in (snapshot, direct) if c and c[2] == version), None)
                if value is None:
                    if provider == "codex":
                        status = _codex_status(version, uid)
                        if status is None:
                            return None
                    else:
                        data = _claude_status(paths[0], version[0][1][1], uid, self.root)
                        if not data:
                            return None
                        cwd, status = data
                    value = paths, cwd, version, provider, status
                if (self._published is published and all(_stamp(p, v[0]) == v for p, v in version)):
                    self._direct[uid] = value
                    return value
            except (OSError, KeyError, TypeError, ValueError, AttributeError, RecursionError, OverflowError):
                continue
        return None

    def refresh(self):
        with self.lock:
            files = {}
            failed = 0
            for path, provider in self._files():
                try:
                    stat = path.stat()
                    files[path] = provider, stat.st_size, stat.st_mtime_ns
                except OSError:
                    failed += 1
            known = known_projects(self.root)
            try:
                book_version = self.book.signature()
            except (OSError, ValueError):
                book_version = "unavailable"
            signature = files, codex_titles.signature(self.codex_home), book_version, known
            if self.signature == signature and not failed:
                return
            self.headers = {p: v for p, v in self.headers.items() if p in files}
            self.cache = {p: v for p, v in self.cache.items() if p in files}
            locations, seeds, children = defaultdict(dict), set(), defaultdict(set)
            for path, version in sorted(files.items(), key=lambda item: item[1][2]):
                try:
                    if self.headers.get(path, (None,))[0] != version:
                        self.headers[path] = version, self._header(path, version[0])
                    uid, owner, scoped = self.headers[path][1]
                    if not uid:
                        continue
                    # Codex can rotate a single thread through multiple dated rollout files.
                    # If the identical file also exists in the archive, prefer its newest copy.
                    locations[uid][path.name] = path
                    if owner:
                        children[owner].add(uid)
                    if self.include_all or scoped:
                        seeds.add(uid)
                except (KeyError, AttributeError, TypeError, OSError, ValueError, RecursionError):
                    failed += 1

            # Follow explicit IDs across working directories, including temporary CLI jobs.
            queue = [(uid, False) for uid in seeds]
            visited, records, selected, sources, projects = set(), [], set(), {}, {}
            while queue:
                uid, linked = queue.pop()
                if uid in visited or uid not in locations:
                    continue
                parts = sorted(locations[uid].values(), key=lambda p: p.name)
                path = parts[0]
                version = tuple((part, files[part]) for part in parts)
                try:
                    if self.cache.get(path, (None,))[0] != version:
                        if files[path][0] == "codex":
                            raw = codex.parse(path, continuations=parts[1:], root=self.root)
                        else:
                            raw = claude.parse(path, root=self.root)
                        scoped = bool(raw and (in_scope(raw["cwd"], self.root) or
                                              (not raw["cwd"] and self.headers[path][1][2])))
                        self.cache[path] = (version, normalize(raw) if raw and raw["turns"] else None,
                                            scoped, raw.get("cwd") if raw else None,
                                            raw.get("projectHints", []) if raw else [])
                    _, node, scoped, cwd, hints = self.cache[path]
                except (OSError, KeyError, AttributeError, ValueError, TypeError, RecursionError, OverflowError):
                    failed += 1
                    continue
                if not node or not (self.include_all or scoped or linked):
                    continue
                visited.add(uid)
                if scoped:
                    projects[uid] = guess_project(self.root, cwd, hints, known)
                if uid in seeds and (self.include_all or scoped):
                    selected.add(uid)
                    if scoped and cwd and not node["parent"] and all(self.headers[x][1][2] for x in parts):
                        sources[uid] = (tuple(parts), cwd, version)
                records.append(node)
                queue.extend((child, True) for child in children[uid])
                queue.extend((e["target"], True) for t in node["turns"] for e in t["events"] if e.get("target"))
            # Renaming a thread changes only the index. Keep the transcript cache independent.
            names = codex_titles.titles(self.codex_home, {n["id"] for n in records if n["provider"] == "codex"})
            records = [dict(n, title=clean_title(names[n["id"]]) or n["title"])
                       if n["provider"] == "codex" and n["id"] in names else n for n in records]
            sessions, traces = build(records, selected)
            automatic = {uid: projects.get(uid, "") for uid in traces}
            try:
                project_data = self.book.snapshot(automatic, known)
            except (OSError, ValueError):
                # Corrupt preferences must not block access to the underlying CLI history.
                project_data = None
            # Private process state only. Never serialize paths in monitor snapshots.
            # Replace the complete snapshot in one assignment. Reading one
            # unchanged conversation need not wait for a full dashboard scan.
            chat_sources = {
                k: (*v, traces[k]["summary"]["provider"], traces[k]["summary"]["status"])
                for k, v in sources.items() if k in traces and not traces[k]["summary"].get("orphan")
            }
            self.sessions, self.traces = sessions, traces
            self.known, self.automatic, self.project_data = known, automatic, project_data
            self.chat_sources = chat_sources
            self._published = chat_sources, frozenset(visited - chat_sources.keys())
            self._direct = {}
            self.signature = signature if not failed else None
            self.failed = failed
            self.revision = time.time_ns() // 1_000_000
            self._overview = sessions, self.revision, failed, project_data

    def _refresh_background(self):
        with self._start_lock:
            now = time.monotonic()
            if (not self._scan or not self._scan.is_alive()) and now - self._last_start >= 1:
                self._last_start = now
                self._scan = Thread(target=self.refresh, name="monitor-index", daemon=True)
                self._scan.start()
            scan = self._scan
        if not self.revision and scan:
            scan.join(.25)
        return bool(scan and scan.is_alive())

    def overview(self, *, background=False):
        if background:
            refreshing = self._refresh_background()
        else:
            self.refresh()
        sessions, revision, failed, project_data = self._overview
        result = dict(sessions=sessions, revision=revision, failed=failed, projects=project_data,
                    scope="Tất cả thư mục" if self.include_all else self.root.name,
                    sources={"codex": any((self.codex_home / d).is_dir() for d in ("sessions", "archived_sessions")),
                             "claude": self.projects.is_dir()})
        if background:
            result["refreshing"] = refreshing
        return result

    def edit_projects(self, request):
        self.refresh()
        with self.lock:
            try:
                result = self.book.edit(request, self.automatic, self.known)
            except ValueError as exc:
                return {"error": str(exc)}
            except OSError:
                return {"error": "Không lưu được danh sách dự án trên máy nguồn."}
            self.project_data = {key: value for key, value in result.items() if key != "changedId"}
            self.revision = max(self.revision + 1, time.time_ns() // 1_000_000)
            self._overview = self.sessions, self.revision, self.failed, self.project_data
            self.signature = None
            return result
