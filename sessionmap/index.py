"""Join CLI records by explicit identifiers and calculate non-overlapping time."""
from __future__ import annotations

import json
import ntpath
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

from .common import clean_title, safe

UUID = r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}"
FIELDS = ("input", "read", "write", "output", "reasoning", "total")
_VN = timezone(timedelta(hours=7))


def in_scope(cwd, root):
    import posixpath

    if not cwd or not root:
        return False
    # Select by the recorded path, not by the OS serving the dashboard.
    if str(root).startswith("/") and not str(root).startswith("//"):
        here, base = posixpath.normpath(str(cwd)), posixpath.normpath(str(root))
        return here == base or here.startswith(base.rstrip("/") + "/")

    def windows_key(path):
        value = ntpath.normcase(str(path))
        if value.startswith("\\\\?\\unc\\"):
            value = "\\\\" + value[8:]
        return ntpath.normpath(value.removeprefix("\\\\?\\"))

    here, base = windows_key(cwd), windows_key(root)
    return here == base or here.startswith(base.rstrip("\\") + "\\")


def union_ms(pairs):
    total = last = 0
    for start, end in sorted((a, b) for a, b in pairs if a is not None and b is not None and b >= a):
        total += max(0, end - max(start, last))
        last = max(last, end)
    return total


def _lines(output):
    if isinstance(output, list):
        for item in output:
            yield from _lines(item)
    elif isinstance(output, dict):
        if output.get("type") in ("output_text", "text"):
            yield from _lines(output.get("text"))
        else:
            yield output
    elif isinstance(output, str):
        for line in output.splitlines():
            line = line.strip()
            if line.startswith("{"):
                try:
                    yield json.loads(line)
                except (ValueError, RecursionError):
                    pass
            else:
                yield line


def bridge(event, source):
    """Only inspect output from an identified CLI tool invocation, never conversation text."""
    command = event.get("_command") or ""
    ids = set()
    for row in _lines(event.get("_result")):
        if source == "claude":
            if isinstance(row, str):
                match = re.fullmatch(rf"(?:codex )?session id:\s*({UUID})", row, re.I)
                if match:
                    ids.add(match[1].lower())
            elif row.get("type") == "thread.started":
                ids.add(safe(row.get("thread_id")).lower())
        elif isinstance(row, dict) and (row.get("type") == "result" or
                                       (row.get("type"), row.get("subtype")) == ("system", "init")):
            ids.add(safe(row.get("session_id")).lower())
    flags = r"(?:--resume|-r|--session-id)" if source == "codex" else "resume"
    ids.update(i.lower() for i in re.findall(rf"""(?<!\S){flags}[=\s]+["']?({UUID})\b""", command, re.I))
    ids = {i for i in ids if re.fullmatch(UUID, i)}
    if len(ids) == 1:
        event["target"] = ids.pop()
    if re.search(r"(?:^|\s)(?:--resume|-r|--continue|-c|resume)(?:\s|=|$)", command):
        event["reused"] = True


def normalize(raw):
    """Allowlist the fields that can cross the local HTTP boundary. Never cache tool I/O."""
    node = {k: safe(raw.get(k)) for k in ("id", "provider", "label", "model")}
    node["title"] = clean_title(raw.get("title"))
    node["label"] = node["label"] or ("Claude Code" if node["provider"] == "claude" else "Codex")
    node["parent"] = safe(raw.get("parent")) or None
    node["warnings"] = list(dict.fromkeys(raw.get("warnings", [])))
    node["turns"] = []
    totals = dict.fromkeys(FIELDS, 0)
    spans, requests, tools, errors = [], 0, 0, 0
    for original in raw["turns"]:
        first_span = len(spans)
        turn = {k: original[k] for k in ("start", "end", "status")}
        turn["events"] = []
        node["turns"].append(turn)
        if node["provider"] == "codex":
            spans.append((turn["start"], turn["end"]))
        for item in original["events"]:
            kind = item["kind"]
            if kind == "bridge":
                bridge(item, node["provider"])
            event = {"kind": kind, "name": safe(item.get("name"), kind),
                     "start": item.get("start"), "end": item.get("end")}
            if safe(item.get("target")):
                event["target"] = item["target"]
            if item.get("reused"):
                event["reused"] = True
            if item.get("error"):
                errors += 1
                event["error"] = True
            if kind == "llm":
                if item.get("usage"):
                    requests += 1
                    event["usage"] = {k: int(item["usage"].get(k, 0)) for k in FIELDS}
                    for key in FIELDS:
                        totals[key] += event["usage"][key]
            else:
                tools += 1
            if node["provider"] == "claude":
                spans.append((event["start"], event["end"]))
            turn["events"].append(event)
        windows = [(a, b) for a, b in spans[first_span:] if a is not None and b is not None and b >= a]
        turn["ms"] = union_ms(windows) if windows else None
        if turn["status"] == "error":
            errors += 1
    if not requests:
        node["warnings"].append("Chưa có số liệu token.")
    valid = [(a, b) for a, b in spans if a is not None and b is not None and b >= a]
    node.update(usage=totals if requests else None, requests=requests, tools=tools, errors=errors,
                ms=union_ms(valid) if valid else None, _spans=valid)
    return node


def build(records, seeds):
    """Build a forest. A reused CLI thread is a link, never an extra bill for its history."""
    nodes = {r["id"]: r for r in records}
    parent = {k: n["parent"] for k, n in nodes.items() if n["parent"] in nodes}
    callers = defaultdict(set)
    reused = set()
    for uid, node in nodes.items():
        for turn in node["turns"]:
            for ev in turn["events"]:
                target = ev.get("target")
                if ev["kind"] == "bridge" and target in nodes and nodes[target]["provider"] != node["provider"]:
                    callers[target].add(uid)
                    target_turns = nodes[target]["turns"]
                    if ev.get("reused") or (target_turns and ev["start"] and
                                            target_turns[0]["start"] < ev["start"] - 2000):
                        reused.add(target)
                elif ev["kind"] == "agent" and target in nodes:
                    parent[target] = uid
    for target, owners in callers.items():
        if len(owners) == 1 and target not in reused:
            parent.setdefault(target, next(iter(owners)))
    for uid in list(parent):
        seen = set()
        cursor = uid
        while cursor in parent:
            if cursor in seen:
                del parent[cursor]
                break
            seen.add(cursor)
            cursor = parent[cursor]
    children = defaultdict(list)
    for child, owner in parent.items():
        children[owner].append(child)

    def root(uid):
        while uid in parent:
            uid = parent[uid]
        return uid

    roots = {root(k) for k in (seeds | set(callers)) if k in nodes}
    summaries, traces = [], {}
    for uid in roots:
        group, spans, unresolved = [], [], 0
        calls = Counter()
        queue = [uid]
        while queue:
            key = queue.pop(0)
            n = nodes[key]
            queue.extend(sorted(children[key], key=lambda i: (nodes[i]["turns"] or [{"start": 0}])[0]["start"]))
            spans.extend(n["_spans"])
            public = {k: v for k, v in n.items() if k not in ("_spans", "turns")}
            public.update(parent=parent.get(key), turns=[])
            for t in n["turns"]:
                events = []
                for ev in t["events"]:
                    target = ev.get("target")
                    if ev["kind"] == "bridge":
                        calls[n["provider"]] += 1
                    if ev["kind"] == "bridge" and target in callers and key in callers[target]:
                        if parent.get(target) != key:
                            ev = dict(ev, ref=root(target))
                    elif ev["kind"] in ("agent", "bridge") and target not in nodes:
                        ev = dict(ev, unresolved=True)
                        unresolved += 1
                    events.append(ev)
                public["turns"].append(dict(t, events=events))
            group.append(public)
        turns = [t for n in group for t in n["turns"]]
        if not turns:
            continue
        main = group[0]
        start = min(t["start"] for t in turns)
        if not main["title"]:
            provider = "Codex" if main["provider"] == "codex" else "Claude"
            try:
                local = datetime.fromtimestamp(start / 1000, _VN)
                main["title"] = f"Phiên {provider} · {local:%d/%m %H:%M}"
            except (ValueError, OverflowError, OSError):
                main["title"] = f"Phiên {provider}"
        usage = [n["usage"] for n in group if n["usage"]]
        totals = {k: sum(u[k] for u in usage) for k in FIELDS} if usage else None
        summary = dict(id=uid, provider=main["provider"], model=main["model"], label=main["label"],
                       title=main["title"], start=start, end=max(t["end"] for t in turns),
                       status=main["turns"][-1]["status"] if main["turns"] else "unknown",
                       ms=union_ms(spans) if spans else None, usage=totals, total=totals["total"] if totals else None,
                       tools=sum(n["tools"] for n in group), errors=sum(n["errors"] for n in group),
                       requests=sum(n["requests"] for n in group), count=len(group), turns=len(main["turns"]),
                       unresolved=unresolved, partial=len(usage) < len(group) or bool(unresolved) or
                       any("token" in w or "dòng" in w for n in group for w in n["warnings"]),
                       providers=sorted({n["provider"] for n in group}),
                       members=[(n["id"], n["label"], n["model"]) for n in group])
        # An invocation is known even when the CLI did not persist a child log.
        # Keep providers/count limited to actual nodes with a transcript.
        if calls:
            summary["cliCalls"] = dict(calls)
        summaries.append(summary)
        traces[uid] = {"summary": summary, "nodes": group}
    return sorted(summaries, key=lambda s: s["end"], reverse=True), traces
