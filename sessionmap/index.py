"""Join CLI records by explicit identifiers and calculate non-overlapping time."""
from __future__ import annotations

import json
import ntpath
import re
import shlex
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
        if "\n" in output and output.lstrip().startswith("{"):
            try:
                row = json.loads(output)
            except (ValueError, RecursionError):
                pass
            else:
                if isinstance(row, dict):
                    yield row
                    return
        for line in output.splitlines():
            line = line.strip()
            if line.startswith("{"):
                try:
                    yield json.loads(line)
                except (ValueError, RecursionError):
                    pass
            else:
                yield line


def _codex_resume(command):
    """Only a resume subcommand can select an older Codex thread. -c is config."""
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|()")
        lexer.whitespace_split = True
        argv = list(lexer)
    except ValueError:
        return None
    # Stop at the first positional argument. Never search inside prompt text.
    values = {"-c", "--config", "-m", "--model", "-C", "--cd", "-s", "--sandbox",
              "-i", "--image", "-o", "--output-last-message", "--output-schema",
              "--color", "-p", "--profile", "--add-dir", "--enable", "--disable"}
    for i, executable in enumerate(argv):
        if not re.fullmatch(r"codex(?:\.exe|\.cmd|\.ps1)?", ntpath.basename(executable), re.I):
            continue
        wrapped = i >= 2 and argv[i-2] == "timeout" and re.fullmatch(r"\d+[smh]?", argv[i-1])
        if i and not wrapped and argv[i-1] not in ("&&", "||", ";", "|", "&", "(", "npx", "command",
                                                  "time", "do", "then"):
            continue
        args = iter(argv[i+1:])
        subcommand = next(args, "")
        if subcommand not in ("exec", "resume"):
            return None
        resumed = subcommand == "resume"
        for arg in args:
            if arg in ("-", "--", "&&", "||", ";", "|", "&", ")"):
                break
            if arg in values:
                next(args, None)
            elif arg == "--last" and resumed:
                break
            elif arg.startswith("-"):
                continue
            elif not resumed and arg == "resume":
                resumed = True
            else:
                if resumed and re.fullmatch(UUID, arg):
                    return arg.lower()
                break
        return "" if resumed else None
    return None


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
        elif isinstance(row, dict):
            if (row.get("type") == "result" or set(row) == {"session_id"} or
                    (row.get("type"), row.get("subtype")) == ("system", "init")):
                ids.add(safe(row.get("session_id")).lower())
        elif isinstance(row, str) and (match := re.fullmatch(rf"Claude session id:\s*({UUID})", row, re.I)):
            ids.add(match[1].lower())
    if source == "codex":
        # Flags in quoted prompt text must never select a different transcript.
        try:
            args = shlex.split(command, comments=True)
        except ValueError:
            args = []
        for i, arg in enumerate(args):
            if arg == "--":
                break
            flag, sep, value = arg.partition("=")
            if flag in ("--resume", "-r", "--continue", "-c"):
                event["reused"] = True
            if flag == "--no-session-persistence":
                event["ephemeral"] = True
            if flag in ("--session-id", "--resume", "-r"):
                ids.add((value if sep else args[i+1] if i+1 < len(args) else "").lower())
    elif (resume := _codex_resume(command)) is not None:
        event["reused"] = True
        if resume:
            ids.add(resume)
    ids = {i for i in ids if re.fullmatch(UUID, i)}
    if len(ids) == 1 and not event.get("ephemeral"):
        event["target"] = ids.pop()


def normalize(raw):
    """Allowlist the fields that can cross the local HTTP boundary. Never cache tool I/O."""
    node = {k: safe(raw.get(k)) for k in ("id", "provider", "label", "model")}
    node["title"] = clean_title(raw.get("title"))
    node["label"] = node["label"] or ("Claude Code" if node["provider"] == "claude" else "Codex")
    node["parent"] = safe(raw.get("parent")) or None
    if raw.get("orphan") is True:
        node["orphan"] = True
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
                # A partial archive rebuild may not contain the referenced root.
                if kind in ("agent", "bridge") and safe(item.get("ref")):
                    event["ref"] = item["ref"]
            if item.get("reused"):
                event["reused"] = True
            if kind == "bridge" and node["provider"] == "codex":
                for field in ("viaExec", "ephemeral", "initialize"):
                    if item.get(field) is True:
                        event[field] = True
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


def _lineage(group):
    """Small, searchable projection of the resolved tree. References never own usage."""
    result, links = {}, {}
    root = group[0]["id"]
    if group[0].get("orphan"):
        result["orphan"] = True
    if len(group) > 1:
        result["branches"] = [
            dict(id=n["id"], parent=n["parent"], provider=n["provider"], title=n.get("title", ""),
                 label=n["label"], total=(n.get("usage") or {}).get("total"))
            for n in group[1:]]
    for n in group:
        for turn in n["turns"]:
            for event in turn["events"]:
                ref = event.get("ref")
                if ref and ref != root and event.get("target"):
                    links[n["id"], ref, event["target"]] = None
    if links:
        result["links"] = [{"from": caller, "root": owner, "target": target}
                           for caller, owner, target in links]
    return result


def build(records, seeds):
    """Build a forest. A reused CLI thread is a link, never an extra bill for its history."""
    nodes = {r["id"]: r for r in records}
    parent = {k: n["parent"] for k, n in nodes.items() if n["parent"] in nodes and n["parent"] != k}
    orphans = {k for k, n in nodes.items() if n.get("orphan") or (n["parent"] and k not in parent)}
    callers, native = defaultdict(set), defaultdict(set)
    first_call = {}
    for uid, node in nodes.items():
        for turn in node["turns"]:
            for ev in turn["events"]:
                target = ev.get("target")
                if ev["kind"] == "bridge" and target in nodes and nodes[target]["provider"] != node["provider"]:
                    callers[target].add(uid)
                    # Ownership is established at launch. A later resume by
                    # the same caller cannot turn its own child into a root.
                    # When timestamps tie, prefer the safer reference.
                    call = (ev["start"] or 0, not ev.get("reused"))
                    first_call[target] = min(first_call.get(target, call), call)
                elif (ev["kind"] == "agent" and target in nodes and target != uid
                      and nodes[target]["provider"] == node["provider"]):
                    native[target].add(uid)
    for target, owners in native.items():
        declared = parent.get(target)
        if len(owners) != 1:
            if not declared:
                orphans.add(target)
            continue
        caller = next(iter(owners))
        # Claude stores every nested agent under the same root's subagents directory.
        # A unique launch by a sibling in that directory gives the immediate parent.
        if not declared or (nodes[target]["provider"] == "claude" and not declared.startswith("agent-")
                            and nodes[caller]["parent"] == declared):
            parent[target] = caller
    for target, owners in callers.items():
        start, fresh = first_call[target]
        turns = nodes[target]["turns"]
        if len(owners) == 1 and fresh and not (turns and start and turns[0]["start"] < start - 2000):
            parent.setdefault(target, next(iter(owners)))
    for uid in list(parent):
        seen = set()
        cursor = uid
        while cursor in parent:
            if cursor in seen:
                cycle = [cursor]
                while parent[cycle[-1]] != cursor:
                    cycle.append(parent[cycle[-1]])
                # Break inferred links before explicit ones, independent of scan order.
                cut = min(cycle, key=lambda k: (nodes[k]["parent"] == parent[k], k))
                del parent[cut]
                orphans.add(cut)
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
    roots |= {root(k) for k in orphans & native.keys() if any(root(owner) in roots for owner in native[k])}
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
            public = {k: v for k, v in n.items() if k not in ("_spans", "turns", "orphan")}
            public.update(parent=parent.get(key), turns=[])
            if key == uid and key in orphans:
                public["orphan"] = True
            for t in n["turns"]:
                events = []
                for ev in t["events"]:
                    target = ev.get("target")
                    if target in nodes and "ref" in ev:
                        ev = dict(ev)
                        del ev["ref"]
                    if ev["kind"] == "bridge":
                        calls[n["provider"]] += 1
                    if ev["kind"] == "bridge" and target in callers and key in callers[target]:
                        if parent.get(target) != key:
                            ev = dict(ev, ref=root(target))
                    elif ev["kind"] == "agent" and target in nodes and root(target) != uid:
                        ev = dict(ev, ref=root(target))
                    elif (ev["kind"] in ("agent", "bridge") and target not in nodes
                          and not ev.get("initialize") and not ev.get("ref")):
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
        summary.update(_lineage(group))
        # An invocation is known even when the CLI did not persist a child log.
        # Keep providers/count limited to actual nodes with a transcript.
        if calls:
            summary["cliCalls"] = dict(calls)
        summaries.append(summary)
        traces[uid] = {"summary": summary, "nodes": group}
    return sorted(summaries, key=lambda s: s["end"], reverse=True), traces
