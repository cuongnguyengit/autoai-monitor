"""The Chat path must not wait for an unrelated dashboard parse."""
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sessionmap import store as module
from sessionmap.store import Store


UID = "9e248d81-638a-49e4-a728-804dc7764bae"
OTHER = "be6f5b56-9b51-4fc9-bbaa-67321e30bce6"


def write(path, *rows):
    path.parent.mkdir(exist_ok=True, parents=True)
    with path.open("ab") as handle:
        for row in rows:
            handle.write(json.dumps(row).encode() + b"\n")


def event(kind):
    return dict(type="event_msg", timestamp=1700000000, payload=dict(type=kind))


class DirectLookupTest(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        root = self.base / "workspace"
        root.mkdir()
        self.s = Store(root, self.base / "codex", self.base / "claude")
        self.first = self.s.codex_home / "sessions" / f"rollout-1-{UID}.jsonl"

    def header(self, **extra):
        data = dict(id=UID, cwd=str(self.s.root))
        return dict(type="session_meta", payload={**data, **extra})

    def test_refresh_in_progress_does_not_block_a_new_chat(self):
        entered, release = threading.Event(), threading.Event()
        original = module.codex.parse
        def slow(*args, **kwargs):
            entered.set()
            if not release.wait(5):
                raise AssertionError("waiting for the dashboard lock")
            return original(*args, **kwargs)

        write(self.first, self.header(), event("task_complete"))
        with patch.object(module.codex, "parse", side_effect=slow):
            try:
                info = self.s.overview(background=True)
                self.assertTrue(info["refreshing"])
                self.assertTrue(entered.wait(1))
                self.assertEqual(self.s.chat_source(UID, sending=True)[-1], "done")
                added = self.first.parent / f"rollout-2-{OTHER}.jsonl"
                write(added, self.header(id=OTHER), event("task_started"))
                self.assertEqual(self.s.chat_source(OTHER)[-1], "open")
                self.assertFalse(release.is_set())
            finally:
                release.set()
                self.s._scan.join(2)
        self.assertFalse(self.s._scan.is_alive())
        self.assertTrue(self.s.revision)
        self.assertEqual(self.s.chat_source(OTHER)[-1], "open")

    def test_keep_last_snapshot_until_publication(self):
        write(self.first, self.header(), event("task_complete"))
        old = self.s.overview()
        with self.s.lock:
            write(self.first, event("task_started"))
            while_busy = self.s.overview(background=True)
            self.assertEqual(while_busy["revision"], old["revision"])
            self.assertEqual(while_busy["sessions"], old["sessions"])
            self.assertTrue(while_busy["refreshing"])
            self.assertEqual(self.s.chat_source(UID, sending=True)[-1], "open")
        self.s._scan.join(3)
        self.assertEqual(self.s.overview()["sessions"][0]["status"], "open")

    def test_rotation_and_archive_change_revision_on_send(self):
        write(self.first, self.header(), event("task_complete"))
        self.s.refresh()
        first = self.s.chat_source(UID)
        self.assertEqual(first, self.s.chat_sources[UID])
        next_part = self.first.parent / "rollout-2.jsonl"
        write(next_part, self.header(), event("task_started"))
        rotated = self.s.chat_source(UID, sending=True)
        self.assertNotEqual(rotated[2], first[2])
        self.assertEqual(rotated[-1], "open")
        self.assertEqual(self.s.chat_source(UID), rotated)
        archive = self.s.codex_home / "archived_sessions" / next_part.name
        archive.parent.mkdir()
        next_part.rename(archive)
        moved = self.s.chat_source(UID)
        self.assertIn(archive, moved[0])
        self.assertNotEqual(rotated[2], moved[2])
        self.assertEqual(moved, self.s.chat_source(UID, sending=True))

    def test_disallow_child_and_outside_workspace_when_cold_or_replaced(self):
        for metadata in (dict(cwd=str(self.base)), dict(source={"subagent": "other"}),
                         dict(parent_thread_id=OTHER)):
            self.first.unlink(missing_ok=True)
            write(self.first, self.header(**metadata), event("task_complete"))
            self.assertIsNone(self.s.chat_source(UID, sending=True))
        self.first.unlink()
        write(self.first, self.header(), event("task_complete"))
        self.assertIsNotNone(self.s.chat_source(UID))
        write(self.first.parent / "next.jsonl", self.header(cwd=str(self.base)), event("task_complete"))
        self.assertIsNone(self.s.chat_source(UID, sending=True))
        self.assertIsNone(self.s.chat_source("../" + UID, sending=True))

    def test_recheck_when_the_log_changes_while_being_read(self):
        write(self.first, self.header(), event("task_complete"))
        check = module._codex_status
        def change(*args):
            result = check(*args)
            if result == "done":
                write(self.first, event("task_started"))
            return result
        with patch.object(module, "_codex_status", side_effect=change):
            self.assertEqual(self.s.chat_source(UID, sending=True)[-1], "open")

    def test_large_rollout_reads_only_the_header_and_bounded_tail(self):
        write(self.first, self.header(), event("task_started"))
        with self.first.open("ab") as handle:
            handle.write(b"x" * 2000000 + b"\n")
        write(self.first, event("task_complete"))
        with patch.object(module.codex, "parse", side_effect=AssertionError("full scan")):
            self.assertEqual(self.s.chat_source(UID)[-1], "done")
            write(self.first, event("task_started"))
            self.assertEqual(self.s.chat_source(UID, sending=True)[-1], "open")

    def test_claude_lookup_checks_workspace_and_rejects_sidechains(self):
        path = self.s.projects / self.s.project / (UID + ".jsonl")
        user = dict(type="user", cwd=str(self.s.root), message={"content": "fixture"}, timestamp=1700000000)
        write(path, user)
        self.assertEqual(self.s.chat_source(UID)[-1], "open")
        for row in (dict(user, cwd=str(self.base)), dict(user, isSidechain=True, agentId="child")):
            path.unlink()
            write(path, row)
            self.assertIsNone(self.s.chat_source(UID, sending=True))

    def test_large_claude_uses_main_metadata_and_terminal_state(self):
        path = self.s.projects / self.s.project / (UID + ".jsonl")
        user = dict(type="user", cwd=str(self.s.root), message={"content": "fixture"}, timestamp=1700000000)
        reply = dict(type="assistant", timestamp=1700000001, message=dict(stop_reason="end_turn"))
        with patch.object(module.claude, "parse", side_effect=AssertionError("full scan")):
            write(path, user, dict(type="api-request-blob", data="x" * 2200000), reply)
            self.assertEqual(self.s.chat_source(UID)[-1], "done")
            write(path, user)
            self.assertEqual(self.s.chat_source(UID, sending=True)[-1], "open")
            for row in (dict(user, cwd=str(self.base)), dict(user, isSidechain=True, agentId="child")):
                path.unlink()
                write(path, row, dict(type="api-request-blob", data="x" * 2200000), reply)
                self.assertIsNone(self.s.chat_source(UID, sending=True))
