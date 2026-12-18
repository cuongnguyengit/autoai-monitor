"""Build dist/autoai-monitor.deb with Python 3.11+ on Linux or Windows."""
from __future__ import annotations

import argparse
import gzip
import io
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
LIB = "usr/lib/autoai-monitor"
COMMAND = "usr/bin/autoai-monitor"
LAUNCHER = b'''#!/bin/sh
python="${AUTOAI_MONITOR_PYTHON:-/usr/bin/python3}"
for option in "$@"; do
    if [ "$option" = --chat ]; then
        exec "$python" -I -X utf8 /usr/lib/autoai-monitor/run_monitor.py "$@"
    fi
done
exec "$python" -I -S -X utf8 /usr/lib/autoai-monitor/run_monitor.py "$@"
'''


def package_files(root: Path) -> dict[str, bytes]:
    """Allowlist the runtime and its notices, excluding test and build files."""
    package = root / "sessionmap"
    paths = [root / "run_monitor.py", package / "requirements-uploads.txt"]
    for source in package.glob("*.py"):
        if not source.name.startswith((".", "test_")) and not source.name.endswith("_test.py") and source.name != "tests.py":
            paths.append(source)
    for folder in (package / "web", package / "integration", root / "LICENSES", package / "LICENSES"):
        for source in folder.rglob("*"):
            if any(p.startswith(".") or p in {"tests", "__pycache__", "node_modules"} for p in source.relative_to(folder).parts):
                continue
            if source.is_file() and source.suffix not in {".pyc", ".pyo"}:
                paths.append(source)
    files = {COMMAND: LAUNCHER}
    for source in paths:
        if source.is_symlink() or not source.resolve().is_relative_to(root):
            raise ValueError(f"Unexpected linked package file: {source.name}")
        files[f"{LIB}/{source.relative_to(root).as_posix()}"] = source.read_bytes()
    if f"{LIB}/sessionmap/web/index.html" not in files:
        raise ValueError("Missing sessionmap/web/index.html")
    return files


def archive(files: dict[str, bytes], epoch: int) -> bytes:
    """Use sorted POSIX paths, fixed root ownership, modes and timestamps."""
    folders = {str(p) for name in files for p in PurePosixPath(name).parents}
    out = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=out, mtime=epoch) as gz:
        with tarfile.open(mode="w", fileobj=gz, format=tarfile.USTAR_FORMAT) as tar:
            for name in sorted(folders | files.keys()):
                info = tarfile.TarInfo("." if name == "." else "./" + name)
                info.mtime = epoch
                info.uname = info.gname = "root"
                if name in folders:
                    info.type, info.mode = tarfile.DIRTYPE, 0o755
                    tar.addfile(info)
                else:
                    info.mode = 0o755 if name == COMMAND else 0o644
                    info.size = len(files[name])
                    tar.addfile(info, io.BytesIO(files[name]))
    return out.getvalue()


def build(root: Path, epoch: int) -> bytes:
    if not 0 <= epoch <= 0xFFFFFFFF:
        raise ValueError("SOURCE_DATE_EPOCH must fit a gzip timestamp")
    files = package_files(root.resolve())
    init = files[f"{LIB}/sessionmap/__init__.py"].decode("utf-8")
    match = re.search(r'''(?m)^__version__\s*=\s*["']([0-9][0-9A-Za-z.+~-]*)["']\s*$''', init)
    if not match:
        raise ValueError("Invalid sessionmap/__init__.py version")
    installed_size = sum((len(content) + 1023) // 1024 for content in files.values())
    installed_size += len({p for name in files for p in PurePosixPath(name).parents if p.parts})
    control = f"""Package: autoai-monitor
Version: {match[1]}
Architecture: all
Maintainer: AutoAI Monitor <45245565+cuongnguyengit@users.noreply.github.com>
Depends: python3 (>= 3.11)
Recommends: python3-tk
Suggests: python3-pip, nodejs, npm
Installed-Size: {installed_size}
Homepage: https://github.com/cuongnguyengit/autoai-monitor
Description: Local session dashboard for Codex and Claude Code
 Explore agent calls, token usage and execution times from local session logs.
""".encode()
    # Debian binary format 2.0 is an ar archive with three ordered members.
    output = io.BytesIO()
    output.write(b"!<arch>\n")
    for name, data in (("debian-binary", b"2.0\n"),
                       ("control.tar.gz", archive({"control": control}, epoch)),
                       ("data.tar.gz", archive(files, epoch))):
        header = f"{name:<16}{epoch:<12}{0:<6}{0:<6}{'100644':<8}{len(data):<10}\x60\n"
        output.write(header.encode("ascii"))
        output.write(data)
        if len(data) % 2:
            output.write(b"\n")
    return output.getvalue()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "dist" / "autoai-monitor.deb")
    args = parser.parse_args()
    dest = args.output.absolute()
    try:
        data = build(ROOT, int(os.getenv("SOURCE_DATE_EPOCH", "0")))
        dest.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".deb-") as tmp:
            staged = Path(tmp) / "autoai-monitor.deb"
            staged.write_bytes(data)
            staged.chmod(0o644)
            if checker := shutil.which("dpkg-deb"):
                for option in ("--info", "--contents"):
                    subprocess.run([checker, option, staged], stdout=subprocess.DEVNULL, check=True)
            staged.replace(dest)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
    print(dest)


if __name__ == "__main__":
    main()
