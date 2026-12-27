"""Synthetic timestamps, OS lock probes and Claude's per-process session files."""
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sessionmap import session_activity as activity


UID = "bbcbedd7-04ab-48ae-8d5a-c401e73edcb2"


class SessionActivityTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.now = time.time_ns()
        self.enterContext(patch.object(activity.time, "time_ns", return_value=self.now))
        self.lock = self.home / "thread-writer-locks" / (UID + ".lock")
        self.descriptor = self.home / "sessions" / f"{os.getpid()}.json"

    def busy(self, provider, *ages):
        stamps = tuple((self.home / f"{i}.jsonl", (provider, 10, self.now - age * 10**9))
                       for i, age in enumerate(ages))
        return activity.session_busy(provider, UID, stamps, self.home)

    def write(self, **values):
        self.descriptor.parent.mkdir(exist_ok=True)
        metadata = dict(sessionId=UID, status="busy", pid=os.getpid(), updatedAt=self.now // 10**6)
        self.descriptor.write_text(json.dumps({**metadata, **values}), encoding="utf-8")

    def test_recent_open_is_held_but_abandoned_logs_recover(self):
        for provider in ("codex", "claude"):
            self.assertTrue(self.busy(provider, 59))
            self.assertTrue(self.busy(provider, 86400, 0))
            self.assertTrue(self.busy(provider, 1, 86400))
            self.assertFalse(self.busy(provider, 60))
            self.assertFalse(self.busy(provider, 86400))
        self.assertEqual(list(self.home.iterdir()), [])

    def test_codex_writer_extends_grace_only_while_locked(self):
        self.lock.parent.mkdir()
        self.lock.touch()
        self.assertFalse(self.busy("codex", 90))
        with self.lock.open("r+b") as stream:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertTrue(self.busy("codex", 90))
            self.assertFalse(self.busy("codex", 300))
        self.assertFalse(self.busy("codex", 90))
        self.assertEqual(self.lock.stat().st_size, 0)

    def test_live_claude_and_fresh_idle_signal(self):
        self.write()
        self.assertTrue(self.busy("claude", 3600))
        self.write(status="waiting_for_permission")
        self.assertTrue(self.busy("claude", 3600))
        self.write(status="idle")
        self.assertFalse(self.busy("claude", 1))
        self.write(status="idle", statusUpdatedAt=self.now // 10**6 - 30000)
        self.assertTrue(self.busy("claude", 1))
        self.write(status=None)
        self.assertTrue(self.busy("claude", 65))
        self.assertFalse(self.busy("claude", 305))

    def test_old_pid_other_session_and_broken_files_do_not_pin_chat(self):
        self.write(sessionId="e80593fe-b651-46ba-b2ac-871a91106c32")
        self.assertFalse(self.busy("claude", 100))
        self.write(pid=-1)
        self.assertFalse(self.busy("claude", 100))
        self.write()
        with patch.object(activity, "_same_process", return_value=False):
            self.assertFalse(self.busy("claude", 100))
        self.descriptor.write_bytes(b"{")
        self.assertFalse(self.busy("claude", 100))
        self.assertTrue(self.busy("claude", 3))

    @unittest.skipUnless(sys.platform in ("win32", "linux"), "requires native process start marker")
    def test_reused_pid_rejected(self):
        pid = os.getpid()
        if sys.platform == "win32":
            start = activity._windows_process_start(pid)
            self.assertTrue(activity._same_process(pid, str(start + 504911232000000000)))
        else:
            start = int(Path("/proc/self/stat").read_bytes().rsplit(b")", 1)[1].split()[19])
        self.assertTrue(activity._same_process(pid, str(start)))
        self.assertFalse(activity._same_process(pid, str(start + 1)))
        self.write(procStart=str(start + 1))
        self.assertFalse(self.busy("claude", 90))
