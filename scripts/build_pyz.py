"""Build the portable Python launcher from the same allowlist as the Debian package."""
from __future__ import annotations

import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_deb import ROOT, LIB, package_files

sys.path.insert(0, str(ROOT))
from sessionmap.install import _MARKER


def build():
    target = ROOT / "dist" / "autoai-monitor.pyz"
    target.parent.mkdir(exist_ok=True)
    contents = {name.removeprefix(LIB + "/"): data for name, data in package_files(ROOT).items()
                if name.startswith(LIB + "/")}
    contents["__main__.py"] = contents.pop("run_monitor.py")
    contents["AUTOAI-MONITOR"] = _MARKER
    with zipfile.ZipFile(target, "w") as out:
        for name, data in sorted(contents.items()):
            if name.endswith(".py"):
                compile(data, name, "exec")
            member = zipfile.ZipInfo(name)
            member.create_system = 3
            member.external_attr = 0o100644 << 16
            out.writestr(member, data, compress_type=zipfile.ZIP_DEFLATED)
    return target


if __name__ == "__main__":
    print(build())
