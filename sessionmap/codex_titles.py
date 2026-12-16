"""Use explicit thread names and fixed topic labels, never copy a first message."""
from __future__ import annotations

import json
from pathlib import Path

from .common import timestamp


def topic(text: str) -> str:
    """Choose only a fixed local topic. No user text becomes a display name."""
    words = text[:2000].casefold()
    if "token" in words and ("dashboard" in words or "monitoring" in words):
        if "codex" in words and "claude" in words:
            return "Theo dõi token Codex và Claude"
        return "Dashboard theo dõi token"
    return ""


def signature(home: Path):
    """Track independent renames and replacement of the append-only index."""
    try:
        stat = (home / "session_index.jsonl").stat()
    except OSError:
        return None
    return stat.st_ino, stat.st_size, stat.st_mtime_ns


def titles(home: Path, ids: set[str]) -> dict[str, str]:
    if not ids:
        return {}
    names, updated = {}, {}
    try:
        with (home / "session_index.jsonl").open("rb") as stream:
            for line in stream:
                try:
                    row = json.loads(line)
                except (ValueError, RecursionError):
                    continue  # A live append can end in a partial row.
                if not isinstance(row, dict) or "thread_name" not in row:
                    continue
                uid, name = row.get("id"), row["thread_name"]
                if not isinstance(uid, str) or uid not in ids or (name is not None and not isinstance(name, str)):
                    continue
                when = timestamp(row.get("updated_at"))
                if when is not None:
                    if uid in updated and updated[uid] > when:
                        continue
                    updated[uid] = when
                # Later lines win timestamp ties. A cleared name removes the old one.
                if name and name.strip():
                    names[uid] = name.strip()
                else:
                    names.pop(uid, None)
    except OSError:
        return {}
    return names
