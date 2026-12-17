"""Project collections for one workspace. CLI transcripts are never opened here."""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import unicodedata
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4


_INVALID = "Dữ liệu dự án không hợp lệ."
_CORRUPT = "Dữ liệu dự án đã hỏng. Không thể ghi đè."
_IO = "Không thể đọc hoặc lưu danh sách dự án trên máy nguồn."
_STALE = "Danh sách dự án đã thay đổi. Hãy tải lại rồi thử lại."
_NAME = "Tên dự án cần từ 1 đến 60 ký tự, không chứa đường dẫn hoặc thông tin bí mật."
_SCOPE = "Hãy chọn các phiên khác nhau trong workspace hiện tại."
_ROOT = "Hãy chọn phiên gốc trong workspace hiện tại."
_SESSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")
_PROJECT = re.compile(r"[ap]-[0-9a-f]{32}")
_PRIVATE = re.compile(
    r"(?i)\b(?:password|passwd|api[ _-]?key|token|secret|authorization|cookie)\s*[=:]|"
    r"\bbearer\s+\S+|\b(?:sk-|gh[pousr]_|github_pat_|xox[baprs]-)[\w-]{8,}|"
    r"\b(?-i:AKIA|ASIA|AIza)[\w-]{16,}|-----BEGIN\b|"
    r"\beyJ[\w-]+\.[\w-]+\.[\w-]+|[\w.-]+@[\w.-]+"
)


def _name(value):
    if not isinstance(value, str) or any(unicodedata.category(c)[0] == "C" for c in value):
        return ""
    text = " ".join(unicodedata.normalize("NFC", value).split())
    check = unicodedata.normalize("NFKC", text)
    if (not 1 <= len(text) <= 60 or check.startswith((".", "~")) or _PRIVATE.search(check)
            or any(c in check for c in "/\\:<>|") or not any(c.isalnum() for c in check)):
        return ""
    return text


def _session(value):
    return (isinstance(value, str) and _SESSION.fullmatch(value) and ".." not in value
            and not _PRIVATE.search(value))


def _auto(name):
    return "a-" + hashlib.sha256(name.casefold().encode()).hexdigest()[:32] if name else ""


def _validate_parents(parents, roots):
    if not isinstance(parents, dict):
        raise ValueError(_INVALID)
    for child, parent in parents.items():
        if (not _session(child) or not _session(parent)
                or roots is not None and (child not in roots or parent not in roots)):
            raise ValueError(_INVALID)
    # Validate the full saved forest, including links hidden from the current workspace view.
    checked = set()
    for child in parents:
        chain = set()
        while child in parents and child not in checked:
            if child in chain:
                raise ValueError("Không thể tạo liên kết vòng giữa các phiên.")
            chain.add(child)
            child = parents[child]
        checked.update(chain)


def _check_independent(parents, sessions):
    # Walk the original forest before changing any edge. Shared ancestors are fine,
    # but selecting an ancestor together with its descendant would flatten a branch.
    selected, checked = set(sessions), set()
    for uid in selected:
        while uid in parents and uid not in checked:
            checked.add(uid)
            uid = parents[uid]
            if uid in selected:
                raise ValueError("Không thể chọn cùng lúc một phiên và phiên con của nó.")


def _validate_pins(data, ids):
    if "pinnedProjects" in data:
        pins = data["pinnedProjects"]
        if (not isinstance(pins, list) or not pins
                or any(not isinstance(pid, str) or pid not in ids for pid in pins)
                or len(pins) != len(set(pins))):
            raise ValueError(_INVALID)
    if "pinnedSessions" in data:
        pins, assigned = data["pinnedSessions"], data["assigned"]
        if not isinstance(pins, dict) or not pins:
            raise ValueError(_INVALID)
        for uid, pid in pins.items():
            if not _session(uid) or not isinstance(pid, str) or pid and pid not in ids:
                raise ValueError(_INVALID)
            # Public snapshots include every root. Disk state only stores explicit
            # assignments and may retain a dormant pin until its parent is detached.
            if "overrides" in data and uid in data.get("parents", {}):
                raise ValueError(_INVALID)
            if ("overrides" in data or uid in assigned or pid.startswith("p-")) and assigned.get(uid) != pid:
                raise ValueError(_INVALID)


def validate_snapshot(data):
    """Validate an archive payload without consulting the filesystem."""
    keys = {"version", "items", "assigned"}
    optional = {"overrides", "parents", "pinnedProjects", "pinnedSessions"}
    if not isinstance(data, dict) or not keys <= data.keys() <= keys | optional:
        raise ValueError(_INVALID)
    version, items, assigned = data["version"], data["items"], data["assigned"]
    if (type(version) is not int or not 0 <= version < 2**53
            or not isinstance(items, list) or not isinstance(assigned, dict)):
        raise ValueError(_INVALID)
    ids, names = set(), set()
    for item in items:
        if not isinstance(item, dict) or set(item) != {"id", "name", "auto"}:
            raise ValueError(_INVALID)
        key, name, auto = item["id"], item["name"], item["auto"]
        if (not isinstance(key, str) or not _PROJECT.fullmatch(key) or key in ids
                or not name or _name(name) != name or name.casefold() in names
                or type(auto) is not bool or auto != key.startswith("a-") or auto and key != _auto(name)):
            raise ValueError(_INVALID)
        ids.add(key)
        names.add(name.casefold())
    for uid, target in assigned.items():
        if not _session(uid) or not isinstance(target, str) or target and target not in ids:
            raise ValueError(_INVALID)
    if "overrides" in data:
        overrides = data["overrides"]
        if (not isinstance(overrides, list) or any(not isinstance(u, str) or u not in assigned for u in overrides)
                or len(overrides) != len(set(overrides))):
            raise ValueError(_INVALID)
        forced = set(overrides)
        if any(pid.startswith("p-") and uid not in forced for uid, pid in assigned.items()):
            raise ValueError(_INVALID)
    if "parents" in data:
        _validate_parents(data["parents"], assigned if "overrides" in data else None)
    _validate_pins(data, ids)
    return data


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError(_CORRUPT)
    return result


@contextmanager
def _lock(path):
    # Keep the lock on a separate inode across atomic replacements of the JSON.
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with path.with_suffix(".lock").open("a+b") as handle:
        handle.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def _view(state, automatic, known):
    # Only explicit assignments live on disk. A missing root must not leak into another view.
    roots = {uid: _name(name) for uid, name in automatic.items() if _session(uid)}
    labels = sorted(set(roots.values()) | {_name(name) for name in known})
    items = {_auto(n): dict(id=_auto(n), name=n, auto=True) for n in labels if n}
    forced = state["assigned"]
    visible = {forced[u] for u in roots.keys() & forced.keys()} | set(state.get("pinnedProjects", ()))
    for item in state["items"]:
        if item["auto"] and item["id"] in visible:
            items.setdefault(item["id"], item)
    used = {item["name"].casefold() for item in items.values()}
    for item in state["items"]:
        if item["auto"]:
            continue
        # A manifest may acquire a name used by a pre-existing manual collection.
        name, number = item["name"], 1
        while name.casefold() in used:
            number += 1
            suffix = f" ({number})"
            name = item["name"][:60-len(suffix)].rstrip() + suffix
        used.add(name.casefold())
        items[item["id"]] = dict(item, name=name)
    assigned = {uid: forced.get(uid, _auto(name)) for uid, name in roots.items()}
    result = dict(version=state["version"], items=sorted(items.values(), key=lambda i: i["name"].casefold()),
                  assigned=assigned, overrides=sorted(roots.keys() & forced.keys()))
    # Native agent ownership wins: only sessions still present as roots can participate.
    parents = {u: p for u, p in state.get("parents", {}).items() if u in roots and p in roots}
    if parents:
        result["parents"] = parents
    if state.get("pinnedProjects"):
        result["pinnedProjects"] = list(state["pinnedProjects"])
    pins = {u: p for u, p in state.get("pinnedSessions", {}).items()
            if assigned.get(u) == p and u not in parents}
    if pins:
        result["pinnedSessions"] = pins
    return result


class ProjectBook:
    def __init__(self, root: Path, *, directory=None):
        folder = Path(directory) if directory is not None else Path.home() / ".autoai-monitor" / "projects"
        scope = os.path.normcase(str(Path(root).resolve()))
        self.path = folder / (hashlib.sha256(scope.encode()).hexdigest() + ".json")

    def signature(self):
        try:
            stat = self.path.stat()
            return stat.st_mtime_ns, stat.st_size
        except FileNotFoundError:
            return None
        except OSError:
            raise ValueError(_IO) from None

    def _read(self):
        try:
            if self.path.is_symlink():
                raise ValueError(_CORRUPT)
            state = validate_snapshot(json.loads(self.path.read_bytes(), object_pairs_hook=_unique))
            if "overrides" in state:
                raise ValueError(_CORRUPT)
            return state
        except FileNotFoundError:
            return dict(version=0, items=[], assigned={})
        except (ValueError, RecursionError):
            raise ValueError(_CORRUPT) from None
        except OSError:
            raise ValueError(_IO) from None

    def _write(self, state):
        payload = json.dumps(validate_snapshot(state), ensure_ascii=False).encode()
        f = tempfile.NamedTemporaryFile(dir=self.path.parent, delete=False)
        try:
            with f:
                f.write(payload)
                f.flush()
                os.fsync(f.fileno())
            os.replace(f.name, self.path)
        finally:
            Path(f.name).unlink(missing_ok=True)

    def snapshot(self, automatic, known=()):
        return _view(self._read(), automatic, known)

    def edit(self, request, automatic, known=()):
        fields = {"create": {"name", "sessions"}, "rename": {"id", "name"},
                  "delete": {"id"}, "move": {"id", "sessions"}, "parent": {"child", "parent"},
                  "attach": {"sessions", "parent"}, "detach": {"sessions"},
                  "pinProject": {"id", "pinned"}, "pinSession": {"id", "session", "pinned"}}
        op = request.get("op") if isinstance(request, dict) else None
        if (not isinstance(op, str) or op not in fields or request.get("action") != "projects"
                or set(request) - {"action", "op", "version"} - fields[op]
                or type(request.get("version")) is not int):
            raise ValueError(_INVALID)
        if op in ("pinProject", "pinSession") and type(request.get("pinned")) is not bool:
            raise ValueError(_INVALID)
        sessions = [request.get("child")] if op == "parent" else request.get("sessions", [])
        if (not isinstance(sessions, list) or op in ("move", "attach", "detach") and not sessions
                or any(not _session(uid) or uid not in automatic for uid in sessions)
                or len(sessions) != len(set(sessions))):
            raise ValueError(_ROOT if op == "parent" else _SCOPE)
        if op in ("parent", "attach"):
            parent = request.get("parent")
            if (parent != "" or op == "attach") and (not _session(parent) or parent not in automatic):
                raise ValueError(_ROOT)
            if parent in sessions:
                raise ValueError("Một phiên không thể làm cha của chính nó.")
        name = _name(request.get("name"))
        if op in ("create", "rename") and not name:
            raise ValueError(_NAME)
        known = tuple(known)
        try:
            with _lock(self.path):
                state = self._read()
                if request["version"] != state["version"]:
                    raise ValueError(_STALE)
                if op in ("parent", "attach", "detach"):
                    parents = state.setdefault("parents", {})
                    if op == "detach":
                        # Validate every visible inbound edge before removing any of them.
                        if any(uid not in parents or parents[uid] not in automatic for uid in sessions):
                            raise ValueError("Mỗi phiên đã chọn phải có liên kết cha thủ công đang hiển thị.")
                        for uid in sessions:
                            del parents[uid]
                    elif parent:
                        if op == "attach":
                            _check_independent(parents, sessions)
                        parents.update(dict.fromkeys(sessions, parent))
                    else:
                        parents.pop(sessions[0], None)
                    if not parents:
                        state.pop("parents")
                    state["version"] += 1
                    self._write(state)
                    return _view(state, automatic, known)
                view = _view(state, automatic, known)
                items = {i["id"]: i for i in view["items"]}
                target = request.get("id")
                if op == "create":
                    target = "p-" + uuid4().hex
                elif not isinstance(target, str) or target not in items and not (
                        op == "move" and target in ("", "auto") or op == "pinSession" and target == ""):
                    raise ValueError("Không tìm thấy dự án đã chọn.")
                elif op in ("rename", "delete") and items[target]["auto"]:
                    raise ValueError("Không thể đổi tên hoặc xóa dự án tự động.")
                if op in ("create", "rename"):
                    if any(k != target and i["name"].casefold() == name.casefold() for k, i in items.items()):
                        raise ValueError("Tên dự án đã tồn tại.")
                    items[target] = dict(id=target, name=name, auto=False)
                assigned = state["assigned"]
                projects = state.get("pinnedProjects", [])
                pins = state.get("pinnedSessions", {})
                if op == "pinProject":
                    if request["pinned"] and target not in projects:
                        projects.append(target)
                    elif not request["pinned"] and target in projects:
                        projects.remove(target)
                if op == "pinSession":
                    uid = request.get("session")
                    if (not _session(uid) or view["assigned"].get(uid) != target
                            or uid in view.get("parents", {})):
                        raise ValueError("Chỉ ghim phiên gốc đang hiển thị trong đúng dự án.")
                    if request["pinned"]:
                        pins[uid] = target
                    else:
                        pins.pop(uid, None)
                if op == "delete":
                    del items[target]
                    assigned = {u: p for u, p in assigned.items() if p != target}
                    projects = [p for p in projects if p != target]
                    pins = {u: p for u, p in pins.items() if p != target}
                for uid in sessions:
                    if target == "auto":
                        assigned.pop(uid, None)
                    else:
                        assigned[uid] = target
                    if pins.get(uid) != assigned.get(uid, _auto(_name(automatic[uid]))):
                        pins.pop(uid, None)
                # Retain names referenced by preferences, even while their roots are hidden.
                used = set(assigned.values()) | set(projects) | set(pins.values())
                for item in state["items"]:
                    if item["auto"] and item["id"] in used:
                        items.setdefault(item["id"], item)
                saved = [i for k, i in items.items() if not i["auto"] or k in used]
                updated = dict(state, version=state["version"] + 1, items=saved, assigned=assigned)
                for key, values in (("pinnedProjects", projects), ("pinnedSessions", pins)):
                    if values:
                        updated[key] = values
                    else:
                        updated.pop(key, None)
                self._write(updated)
                result = _view(updated, automatic, known)
                if op == "create":
                    result["changedId"] = target
                return result
        except OSError:
            raise ValueError(_IO) from None
