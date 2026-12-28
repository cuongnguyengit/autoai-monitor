"""Recognize Claude launches in recorded shell commands without executing them."""
from __future__ import annotations

import ast
import json
import ntpath
import re
import shlex


_PIPE = re.compile(
    r"\s*@'\r?\n(?P<code>.*?)\r?\n'@[ \t]*\|[ \t]*(?:python|py)(?:\.exe)?"
    r"(?:[ \t]+-X[ \t]+utf8)?[ \t]+-[ \t]*(?P<tail>\r?\n.*)?", re.I | re.S,
)
# Some probes check the wrapper exit status and then run a separate local check.
_CHECK = re.compile(
    r"\s*if\s*\(\s*\$LASTEXITCODE(?:\s+-ne\s+0)?\s*\)\s*\{\s*exit\s+\$LASTEXITCODE\s*\}"
    r"\s+python(?:\.exe)?\s+(?:-X\s+utf8\s+)?[\w./\\-]+\.py(?:[ \t]+[\w./\\:=-]+)*\s*", re.I,
)
_UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.I)
_LAUNCH = {"run", "Popen", "check_output", "check_call", "call", "system", "spawn"}
_JOB = re.compile(r"[0-9]{8}-[0-9]{6}-[a-f0-9]{6}")
_PYTHON = re.compile(r"(?:py|python(?:3(?:\.\d+)?)?)(?:\.exe)?", re.I)


def coworker_call(command):
    """Identify the skill's ask/job subcommands, not mentions in a prompt or script."""
    if "cc_cowork.py" not in command.lower() or len(command) > 65536:
        return None
    lexer = shlex.shlex(command.strip(), posix=True, punctuation_chars=";&|<>\n")
    lexer.whitespace_split = True
    lexer.whitespace = " \t\r"
    lexer.escape = ""  # Preserve unquoted Windows paths.
    try:
        argv = list(lexer)
    except ValueError:
        return None
    if argv[:1] == ["&"]:
        argv = argv[1:]
    if not argv or any(re.fullmatch(r"[;&|<>\n]+", arg) for arg in argv):
        return None
    args = iter(argv)
    script = next(args)
    if _PYTHON.fullmatch(ntpath.basename(script)):
        script = next(args, "")
        while script in ("-3", "-B", "-u", "-X", "-Xutf8"):
            if script == "-X" and next(args, "") != "utf8":
                return None
            script = next(args, "")
    if ntpath.basename(script).lower() != "cc_cowork.py":
        return None
    action = next(args, "")
    if action == "job":
        job = next(args, "")
        return ("job", job) if _JOB.fullmatch(job) else None
    if action != "ask":
        return None
    resume, detached = "", False
    for arg in args:
        if arg == "--":
            break
        flag, sep, value = arg.partition("=")
        if flag in ("--dry-run", "--help", "-h"):
            return None
        if flag == "--detach":
            detached = True
        if flag in ("--profile", "--avoid", "--caller", "--mode", "--cwd", "--add-dir", "--model",
                    "--effort", "--resume", "--name", "--timeout", "--prompt-file"):
            if not sep:
                value = next(args, "")
            if flag == "--resume":
                if resume or not _UUID.fullmatch(value):
                    return None
                resume = value.lower()
    return ("detach" if detached else "ask", resume)


def coworker_receipt(output):
    """Only trust the wrapper's JSON envelope. The result text may itself contain arbitrary IDs."""
    if isinstance(output, str):
        output = output.strip()
        if output.startswith(("Exit code:", "Process exited with code ", "Chunk ID:")):
            output = output.partition("\nOutput:")[2].strip()
        try:
            output = json.loads(output)
        except (ValueError, RecursionError):
            return None
    if not isinstance(output, dict):
        return None
    job, uid = output.get("job_id"), output.get("session_id")
    if not isinstance(job, str) or not _JOB.fullmatch(job):
        return None
    if output.get("status") == "running" and uid is None:
        return job, ""
    if type(output.get("ok")) is bool and isinstance(uid, str) and _UUID.fullmatch(uid):
        return job, uid.lower()
    return None


def resolve_coworkers(turns):
    """A detached launch and its later polls describe one call in this Codex thread."""
    detached, results = {}, {}
    for turn in turns:
        for event in turn["events"]:
            call = event.pop("_cowork", None)
            if not call:
                continue
            action, expected = call
            receipt = event.pop("_receipt", None)
            if action != "job" and expected:
                event["reused"] = True
            if not receipt:
                continue
            job, uid = receipt
            if action == "detach" and not uid:
                detached[job] = None if job in detached else (event, expected)
            elif action == "job" and job == expected and uid:
                results.setdefault(job, set()).add(uid)
            elif action == "ask" and uid and (not expected or uid == expected):
                event["target"] = uid
    for job, call in detached.items():
        ids = results.get(job, set())
        if call and len(ids) == 1:
            event, expected = call
            uid, = ids
            if not expected or uid == expected:
                event["target"] = uid


def _flags(values):
    """Ignore input text, model names, config values and all other tool arguments."""
    if not values or values[0] not in ("-p", "--print"):
        return ""
    result = ["claude", "-p"]
    args = iter(values[1:])
    for flag in args:
        if flag in ("--input-format", "--output-format", "--mcp-config", "--model", "--permission-mode"):
            value = next(args, None)
            if value is None:
                return ""
            if flag == "--input-format" and value == "stream-json":
                result.extend((flag, value))
        elif flag in ("--verbose", "--strict-mcp-config"):
            continue
        elif flag in ("--no-session-persistence", "--continue", "-c"):
            result.append(flag)
        elif flag in ("--resume", "-r", "--session-id"):
            uid = next(args, "")
            if not _UUID.fullmatch(uid):
                return ""
            result.extend((flag, uid.lower()))
        elif flag == "--" or not flag.startswith("-"):
            break
        else:
            return ""
    return " ".join(result)


def python_claude_call(cmd: str) -> str:
    """Static recognition only. Require a direct top-level call and literal argv."""
    if len(cmd) > 32768 or "subprocess" not in cmd or "claude" not in cmd.lower():
        return ""
    match = _PIPE.fullmatch(cmd)
    if not match or "\n'@" in match["code"]:
        return ""
    tail = (match["tail"] or "").strip()
    if tail and ("claude" in tail.lower() or not _CHECK.fullmatch(tail)):
        return ""
    try:
        tree = ast.parse(match["code"])
    except (SyntaxError, ValueError, RecursionError, OverflowError):
        return ""
    nodes = list(ast.walk(tree))
    launches = [n for n in nodes if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                and n.func.attr in _LAUNCH]
    if len(launches) != 1:
        return ""
    call, = launches
    if (not isinstance(call.func.value, ast.Name) or call.func.value.id != "subprocess"
            or call.func.attr not in ("run", "Popen") or len(call.args) != 1
            or any(k.arg in (None, "shell", "executable") for k in call.keywords)):
        return ""
    # Exclude examples in functions, branches, mocks, loops and error handlers.
    statements = [s.body[0] if isinstance(s, ast.Try) else s for s in tree.body]
    if not any(isinstance(s, (ast.Assign, ast.Expr)) and s.value is call for s in statements):
        return ""
    imports = {a.name for s in tree.body if isinstance(s, ast.Import) and s.lineno < call.lineno
               for a in s.names if not a.asname}
    if "subprocess" not in imports or any(
        isinstance(n, ast.Name) and n.id in ("subprocess", "shutil") and not isinstance(n.ctx, ast.Load)
        or isinstance(n, ast.Attribute) and (n.attr in ("patch", "setattr") or
            n.attr in ("run", "Popen", "which") and not isinstance(n.ctx, ast.Load)) for n in nodes
    ):
        return ""
    argv = call.args[0]
    if isinstance(argv, ast.Name):
        uses = [n for n in nodes if isinstance(n, ast.Name) and n.id == argv.id and n.lineno <= call.lineno]
        definitions = [s for s in tree.body if isinstance(s, ast.Assign) and s.lineno < call.lineno
                       and len(s.targets) == 1 and isinstance(s.targets[0], ast.Name) and s.targets[0].id == argv.id]
        if len(uses) != 2 or len(definitions) != 1:
            return ""
        argv = definitions[0].value
    if not isinstance(argv, (ast.List, ast.Tuple)) or not argv.elts:
        return ""
    exe, *args = argv.elts
    if (isinstance(exe, ast.Call) and isinstance(exe.func, ast.Attribute) and exe.func.attr == "which"
            and isinstance(exe.func.value, ast.Name) and exe.func.value.id == "shutil" and "shutil" in imports
            and len(exe.args) == 1 and not exe.keywords):
        exe = exe.args[0]
    if (not isinstance(exe, ast.Constant) or not isinstance(exe.value, str)
            or exe.value.lower() not in ("claude", "claude.exe", "claude.cmd")
            or not all(isinstance(a, ast.Constant) and isinstance(a.value, str) for a in args)):
        return ""
    result = _flags([a.value for a in args])
    return result if not tail or "--no-session-persistence" in result else ""
