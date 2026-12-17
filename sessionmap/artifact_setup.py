"""Install the pinned local Open Artifacts runtime and project-scoped CLI integrations."""
from __future__ import annotations

import hashlib
from importlib.resources import files
import json
import os
from pathlib import Path
import shutil
import socket
import stat
import subprocess
import tempfile
import tomllib

VERSION = "0.28.6"
NAME = "open-artifacts"
_MARK = "autoai-monitor managed artifact"
_CLI = "node_modules/@openartifactsai/cli/scripts/open-artifacts.mjs"


def resource(name):
    entry = files("sessionmap").joinpath("integration")
    for part in name.split("/"):
        entry = entry.joinpath(part)
    return entry.read_bytes().replace(b"\r\n", b"\n")


def _base():
    return Path.home() / ".autoai-monitor" / "artifacts"


def _runtime():
    return _base() / ("runtime-" + VERSION)


def _profile(root):
    key = str(root.resolve())
    if os.name == "nt":
        key = key.lower()
    return _base() / "projects" / hashlib.sha256(key.encode()).hexdigest()[:24] / "profile.json"


def port_for(root):
    settings = json.loads(_profile(root).read_bytes())
    port = settings["port"]
    if Path(settings["root"]) != root.resolve() or type(port) is not int or not 1024 <= port <= 65535:
        raise ValueError("Cấu hình Open Artifacts không đúng dự án.")
    return port


def installed(root):
    try:
        return bool((_runtime() / _CLI).is_file() and (_runtime() / "monitor.mjs").is_file()
                    and _profile(root).with_name("ready").is_file()
                    and all((root / file).is_file() for file in (".mcp.json", ".codex/config.toml",
                        ".agents/skills/artifact/SKILL.md", ".claude/skills/artifact/SKILL.md"))
                    and shutil.which("node") and port_for(root))
    except (OSError, ValueError, TypeError, KeyError):
        return False


def command(root, harness="codex"):
    if not installed(root) or harness not in {"codex", "claude-code"}:
        raise ValueError("Hãy chạy Monitor với --setup-artifacts trong dự án này.")
    return [shutil.which("node"), str(_runtime() / "monitor.mjs"), str(root.resolve()), "mcp", "--harness", harness]


def _checked(path, directory=False):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    valid = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    if not valid or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError(f"Không ghi qua liên kết hoặc đường dẫn đặc biệt: {path.name}")
    return True


def _workspace_file(root, name):
    path = root / name
    for p in path.relative_to(root).parents:
        if p.parts:
            _checked(root / p, directory=True)
    if _checked(path):
        if path.stat().st_size > 2 * 1024**2:
            raise ValueError(f"Cấu hình quá lớn: {name}")
        return path, path.read_bytes()
    return path, None


def _atomic(path, content, previous):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        staging = Path(tmp.name)
        tmp.write(content)
    try:
        if previous is None:
            # Hard-linking the temporary file gives us create-if-absent, without clobbering a concurrent edit.
            os.link(staging, path)
        else:
            if not _checked(path) or path.read_bytes() != previous:
                raise ValueError(f"Tệp vừa thay đổi. Hãy chạy lại: {path.name}")
            staging.chmod(stat.S_IMODE(path.stat().st_mode))
            staging.replace(path)
    finally:
        staging.unlink(missing_ok=True)


def _unique(items):
    out = {}
    for key, value in items:
        if key in out:
            raise ValueError("Cấu hình MCP có khóa trùng. Hãy kiểm tra .mcp.json.")
        out[key] = value
    return out


def _configs(root):
    """Validate both clients before touching either. Keep unrelated servers and settings."""
    changes = []
    for name, harness in ((".mcp.json", "claude-code"), (".codex/config.toml", "codex")):
        path, before = _workspace_file(root, name)
        raw = (before or b"").decode("utf-8-sig")
        args = [str(_runtime() / "monitor.mjs"), str(root), "mcp", "--harness", harness]
        codex = harness == "codex"
        try:
            data = tomllib.loads(raw) if codex else json.loads(raw or "{}", object_pairs_hook=_unique)
            servers = data.setdefault("mcp_servers" if codex else "mcpServers", {})
            if not isinstance(servers, dict):
                raise ValueError
        except (ValueError, AttributeError):
            raise ValueError(f"Không đọc được {name}. Giữ nguyên cấu hình hiện có.") from None
        if NAME in servers:
            existing = servers[NAME]
            if (not isinstance(existing, dict) or existing.get("command") != "node"
                    or existing.get("args") != args or existing.get("enabled") is False):
                raise ValueError(f"{name} đã có cấu hình open-artifacts khác. Không ghi đè. "
                                 "Hãy kiểm tra cấu hình này trước khi cài lại.")
            continue
        if codex:
            block = ('[mcp_servers.open-artifacts]\ncommand = "node"\nargs = '
                     + json.dumps(args, ensure_ascii=False) + "\n")
            text = raw + ("\n\n" if raw else "") + block
            tomllib.loads(text)
        else:
            servers[NAME] = {"type": "stdio", "command": "node", "args": args}
            text = json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
        changes.append((path, text.encode(), before))
    for prefix in (".agents", ".claude"):
        for part in ("SKILL.md", "scripts/call.mjs"):
            name = f"{prefix}/skills/artifact/{part}"
            path, before = _workspace_file(root, name)
            after = resource("artifact/" + part)
            if before == after:
                continue
            if before is not None and _MARK.encode() not in before[:1024]:
                raise ValueError(f"{name} đã có nội dung riêng. Không ghi đè skill hiện có.")
            changes.append((path, after, before))
    return changes


def _install_runtime():
    area = _runtime()
    node = shutil.which("node")
    if not node:
        raise RuntimeError("Open Artifacts cần Node.js 22.18+ và npm.")
    try:
        version = subprocess.check_output([node, "-p", "process.versions.node"], timeout=8).decode()
        if tuple(map(int, version.strip().split(".")[:2])) < (22, 18):
            raise RuntimeError("Hãy nâng Node.js lên 22.18 trở lên để dùng Open Artifacts.")
        if not area.exists():
            area.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=area.parent) as tmp:
                stage = Path(tmp) / "runtime"
                stage.mkdir()
                (stage / "package.json").write_bytes(resource("runtime-package.json"))
                (stage / "package-lock.json").write_bytes(resource("runtime-lock.json"))
                npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
                if not npm:
                    raise RuntimeError("Không tìm thấy npm. Hãy cài npm cùng Node.js.")
                print(f"Đang cài Open Artifacts {VERSION}…", flush=True)
                subprocess.run([npm, "ci", "--ignore-scripts", "--no-fund", "--no-audit", "--no-progress"],
                               cwd=stage, check=True, timeout=240)
                if not (stage / _CLI).is_file():
                    raise RuntimeError("Thiếu Open Artifacts CLI sau khi cài.")
                (stage / "monitor.mjs").write_bytes(resource("monitor.mjs"))
                stage.rename(area)
    except subprocess.SubprocessError:
        raise RuntimeError("Cài Open Artifacts thất bại. Kiểm tra Node.js, npm và kết nối mạng.") from None
    if not (area / _CLI).is_file() or not (area / "monitor.mjs").is_file():
        raise RuntimeError("Bộ chạy Open Artifacts chưa đầy đủ. Hãy kiểm tra thư mục " + str(area))
    wrapper = area / "monitor.mjs"
    old, new = wrapper.read_bytes(), resource("monitor.mjs")
    if old != new:
        _atomic(wrapper, new, old)


def setup_artifacts(root):
    root = root.resolve(strict=True)
    changes = _configs(root)
    for folder in (root / "artifacts", root / "outputs", root / "outputs" / "agent-artifacts"):
        _checked(folder, directory=True)
    _install_runtime()
    profile = _profile(root)
    if not profile.exists():
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
            _atomic(profile, json.dumps({"port": port, "root": str(root)}).encode(), None)
    port = port_for(root)
    try:
        probe = subprocess.run([shutil.which("node"), str(_runtime() / "monitor.mjs"), str(root), "monitor-stdin"], cwd=root,
                               input=b'{"action":"list","limit":1}', stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, timeout=40, check=True)
        if not isinstance(json.loads(probe.stdout).get("artifacts"), list):
            raise ValueError
    except (ValueError, AttributeError, subprocess.SubprocessError):
        raise RuntimeError("Không khởi động được thư viện Open Artifacts của dự án. Kiểm tra cổng "
                           + str(port) + " và bộ chạy Node.js.") from None
    # Back up only files that are about to change, outside the project and the npm tree.
    if changes and any(old is not None for _, _, old in changes):
        backup = Path(tempfile.mkdtemp(prefix="before-", dir=profile.parent))
        for path, _, old in changes:
            if old is not None:
                _atomic(backup / path.relative_to(root), old, None)
    for path, data, previous in changes:
        _atomic(path, data, previous)
    ready = profile.with_name("ready")
    if not ready.exists():
        _atomic(ready, b"ok\n", None)
    print(f"Open Artifacts · http://127.0.0.1:{port}/")
    print("Đã cài skill artifact và MCP open-artifacts cho Codex và Claude Code."
          if changes else "Skill và MCP của hai CLI đã sẵn sàng.")
    if changes:
        print("Mở lại hai CLI. Xác nhận dự án tin cậy trong Codex và duyệt MCP trong Claude nếu được hỏi.")
