"""Recognize a single Claude subprocess in a recorded PowerShell/Python pipeline."""
from __future__ import annotations

import ast
import re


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
