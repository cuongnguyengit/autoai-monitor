"""Discover local transcripts and refresh only files whose size or mtime changed."""
from __future__ import annotations

import json
import re
import time
from collections import defaultdict
from pathlib import Path
from threading import Lock

from . import claude, codex, codex_titles
from .common import clean_title, safe
from .index import build, in_scope, normalize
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
        self.lock = Lock()
        self.signature = None
        self.sessions, self.traces = [], {}
        self.revision = 0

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
            self.sessions, self.traces = build(records, selected)
            self.known = known
            self.automatic = {uid: projects.get(uid, "") for uid in self.traces}
            try:
                self.project_data = self.book.snapshot(self.automatic, known)
            except (OSError, ValueError):
                # Corrupt preferences must not block access to the underlying CLI history.
                self.project_data = None
            # Private process state only. Never serialize paths in monitor snapshots.
            # Replace the complete snapshot in one assignment. Reading one
            # unchanged conversation need not wait for a full dashboard scan.
            self.chat_sources = {
                k: (*v, self.traces[k]["summary"]["provider"], self.traces[k]["summary"]["status"])
                for k, v in sources.items() if k in self.traces and not self.traces[k]["summary"].get("orphan")
            }
            self.signature = signature if not failed else None
            self.failed = failed
            self.revision = time.time_ns() // 1_000_000

    def overview(self):
        self.refresh()
        return dict(sessions=self.sessions, revision=self.revision, failed=self.failed, projects=self.project_data,
                    scope="Tất cả thư mục" if self.include_all else self.root.name,
                    sources={"codex": any((self.codex_home / d).is_dir() for d in ("sessions", "archived_sessions")),
                             "claude": self.projects.is_dir()})

    def edit_projects(self, request):
        self.refresh()
        with self.lock:
            try:
                result = self.book.edit(request, self.automatic, self.known)
            except ValueError as exc:
                return {"error": str(exc)}
            except OSError:
                return {"error": "Không lưu được danh sách dự án trên máy nguồn."}
            self.signature = None
            return result
