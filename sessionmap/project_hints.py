"""Classify a workspace using local manifests and explicit path metadata only."""
from __future__ import annotations

import ntpath
import posixpath
import re
from pathlib import Path


_SLUG = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}")


def known_projects(root: Path) -> list[str]:
    """Only manifest parent directory names are public. Never read the YAML."""
    projects = Path(root) / "projects"
    if projects.is_symlink():
        return []
    return sorted(p.parent.name for p in projects.glob("*/project.yaml")
                  if _SLUG.fullmatch(p.parent.name) and not p.parent.is_symlink()
                  and not p.is_symlink() and p.is_file())


class ProjectHints:
    """Keep only distinct slugs, never filenames, commands or contents."""

    def __init__(self, root):
        root = str(root or "")
        self.path = posixpath if root.startswith("/") and not root.startswith("//") else ntpath
        self.root = self._norm(root)
        self.prefix = self.root.rstrip(self.path.sep) + self.path.sep
        self._slugs = set()

    def _norm(self, value):
        if not isinstance(value, str) or not value or len(value) > 4096 or any(c in value for c in "\r\n\0"):
            return ""
        value = self.path.normcase(value)
        if self.path is ntpath:
            if value.startswith("\\\\?\\unc\\"):
                value = "\\\\" + value[8:]
            value = value.removeprefix("\\\\?\\")
        return self.path.normpath(value)

    def _inside(self, path):
        return bool(self.root) and (path == self.root or path.startswith(self.prefix))

    def slug(self, value, cwd=None):
        path = self._norm(value)
        if not path:
            return ""
        if not self.path.isabs(path):
            base = self._norm(cwd)
            if not self._inside(base) or self.path.splitdrive(path)[0]:
                return ""
            path = self.path.normpath(self.path.join(base, path))
        if not self.root or not path.startswith(self.prefix):
            return ""
        parts = path[len(self.prefix):].split(self.path.sep, 2)
        if len(parts) >= 2 and parts[0] in ("projects", "worktrees") and _SLUG.fullmatch(parts[1]):
            return parts[1]
        return ""

    def add(self, value, cwd=None):
        if self._slugs is None:
            return
        if slug := self.slug(value, cwd):
            self._slugs.add(slug)
            if len(self._slugs) > 64:
                self._slugs = None  # Never guess from a truncated collection.

    def tool(self, args, cwd):
        if not isinstance(args, dict):
            return
        for field in ("cwd", "workdir", "file_path", "notebook_path", "path"):
            if field in args:
                self.add(args[field], cwd)

    def codex_item(self, item, cwd):
        if item.get("type") == "CommandExecution":
            self.add(item.get("cwd"), cwd)
        elif item.get("type") == "FileChange":
            changes = item.get("changes")
            if isinstance(changes, dict):
                for path, change in changes.items():
                    self.add(path, cwd)
                    if isinstance(change, dict):
                        self.add(change.get("move_path"), cwd)
            elif isinstance(changes, list):
                for change in changes:
                    if isinstance(change, dict):
                        self.add(change.get("path"), cwd)

    def result(self):
        return sorted(self._slugs or ())


def guess_project(root: Path, cwd: str | None, hints, known) -> str:
    """A known launch directory wins. Otherwise require a single known project."""
    scope = ProjectHints(root)
    if cwd and not scope._inside(scope._norm(cwd)):
        return ""
    projects = {scope.path.normcase(s): s for s in known if isinstance(s, str) and _SLUG.fullmatch(s)}
    if direct := projects.get(scope.slug(cwd)):
        return direct
    candidates = {projects.get(scope.path.normcase(s)) for s in (hints or ())
                  if isinstance(s, str) and _SLUG.fullmatch(s)}
    candidates.discard(None)
    return candidates.pop() if len(candidates) == 1 else ""
