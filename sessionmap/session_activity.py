"""Decide whether an unfinished transcript still represents a live turn.

The parser's 'open' is historical evidence, not a lease. Chat still enforces
the transcript revision and its own running-job lock on every send. Native
Codex remains authoritative when acquiring an existing thread for writing.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import time


_QUIET_SECONDS = 60
_WRITER_SECONDS = 300


def _writer_locked(path: Path) -> bool:
    # Never create a marker. Codex can leave zero-length files after exit.
    try:
        if path.is_symlink() or not path.is_file():
            return False
        with path.open("rb") as handle:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBRLCK, 1)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_SH | fcntl.LOCK_NB)
                fcntl.flock(handle, fcntl.LOCK_UN)
    except FileNotFoundError:
        return False
    except OSError:
        # Access denied or an unprobeable native lock warrants extra grace.
        return True
    return False


def _windows_process_start(pid):
    # Do not call os.kill(pid, 0) on Windows. Query the process read-only.
    import ctypes
    from ctypes.wintypes import BOOL, DWORD, HANDLE, FILETIME

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = (DWORD, BOOL, DWORD)
    kernel.OpenProcess.restype = HANDLE
    kernel.GetProcessTimes.argtypes = (HANDLE,) + (ctypes.POINTER(FILETIME),) * 4
    kernel.CloseHandle.argtypes = (HANDLE,)
    handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    try:
        creation, exit_time, system, user = (FILETIME() for _ in range(4))
        if (not kernel.GetProcessTimes(handle, creation, exit_time, system, user)
                or exit_time.dwHighDateTime or exit_time.dwLowDateTime):
            return None
        return creation.dwHighDateTime << 32 | creation.dwLowDateTime
    finally:
        kernel.CloseHandle(handle)


def _same_process(pid, start):
    # The PID can belong to another process after a crash or reboot.
    try:
        if os.name == "nt":
            created = _windows_process_start(pid)
            # Claude versions report either FILETIME or .NET epoch ticks.
            return created is not None and (not start or int(start) in (created, created + 504911232000000000))
        if sys.platform == "linux":
            fields = Path(f"/proc/{pid}/stat").read_bytes().rsplit(b")", 1)[1].split()
            return fields[0] not in (b"Z", b"X") and (not start or int(start) == int(fields[19]))
        os.kill(pid, 0)
        return True
    except (OSError, ValueError, TypeError, IndexError, OverflowError):
        return False


def _claude_state(home, uid, modified_ns, age):
    """Use only Claude's small local session descriptors, never the transcript text."""
    idle = unknown = False
    try:
        files = (home / "sessions").glob("*.json")
        for path in files:
            try:
                if (not path.stem.isascii() or not path.stem.isdigit() or path.is_symlink()
                        or not path.is_file() or path.stat().st_size > 65536):
                    continue
                with path.open("rb") as handle:
                    record = json.loads(handle.read(65537))
                if not isinstance(record, dict) or record.get("sessionId") != uid:
                    continue
                pid = record.get("pid")
                if (type(pid) is not int or not 0 < pid < 2**31 or str(pid) != path.stem
                        or not _same_process(pid, record.get("procStart"))):
                    continue
                status = record.get("status")
                if status == "idle":
                    updated = record.get("statusUpdatedAt", record.get("updatedAt"))
                    if type(updated) is int and updated >= modified_ns // 1_000_000:
                        idle = True
                elif isinstance(status, str) and status:
                    return True
                else:
                    unknown = True
            except (ValueError, OSError, RecursionError):
                continue
    except OSError:
        pass
    if unknown and age < _WRITER_SECONDS:
        return True
    return False if idle else None


def session_busy(provider, uid, version, home):
    """For a validated 'open' source, re-evaluate liveness even on cached history."""
    if not version:
        return True
    modified = max(stamp[2] for _, stamp in version)
    age = (time.time_ns() - modified) / 1_000_000_000
    if provider == "claude":
        live = _claude_state(home, uid, modified, age)
        if live is not None:
            return live
    if age < _QUIET_SECONDS:
        return True
    # Desktop can retain a writer while the turn is idle. Its lock alone
    # must not permanently disable a separate, non-writing fork.
    return (provider == "codex" and age < _WRITER_SECONDS
            and _writer_locked(home / "thread-writer-locks" / f"{uid}.lock"))
