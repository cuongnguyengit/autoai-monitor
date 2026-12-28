"""No network, no real CLI homes. Exercise the exact Chat job and replay checks."""
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sessionmap import chat, chat_policy, full_access
from sessionmap.store import Store


class ChatDefaultPermission(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.enterContext(patch.object(chat, "executables", return_value={"codex": "fake", "claude": "fake"}))
        self.root = self.home / "workspace"
        self.root.mkdir()
        self.store = Store(self.root, self.home / "codex", self.home / "claude")
        self.uid, self.branch = str(uuid4()), str(uuid4())
        self.calls = []
        self.blocked = False

    def adapter(self, provider, executable, cwd, home, uid, prompt, emit, stop, *, options,
                grant=None, persistent_full=False, fork_from_locked=False):
        self.calls.append((provider, uid, options["permission"], persistent_full, fork_from_locked))
        if options["permission"] == "full":
            full_access.require_grant(grant, provider, cwd, uid)
            with self.assertRaises(full_access.OtpError):
                full_access.require_grant(grant, provider, cwd, uid)
        else:
            self.assertIsNone(grant)
        if self.blocked and not fork_from_locked:
            raise chat.WriterBusy("writer busy")
        if fork_from_locked:
            emit("fork", self.branch)
        else:
            emit("session", uid or self.uid)
        emit("answer", "OK")

    def start(self, enabled):
        hub = chat.Chat(self.store, runner=self.adapter, full_access_default=enabled)
        self.addCleanup(hub.close)
        return hub

    def send(self, **args):
        return dict(dict(action="send", provider="codex", id=None, requestId=str(uuid4()),
                         text="test", options={"permission": "full"}), **args)

    def result(self, hub, req):
        initial = hub.dispatch(req)
        self.assertIn("job", initial, initial)
        self.assertNotIn("_unlockCookie", initial)
        end = time.monotonic() + 4
        while time.monotonic() < end:
            job = hub.dispatch(dict(action="poll", requestId=req["requestId"]))["job"]
            if job["state"] in ("done", "error"):
                return job
            time.sleep(.01)
        self.fail("job timed out")

    def test_setting_is_scoped_to_one_user_and_project_and_fails_closed(self):
        self.assertFalse(chat_policy.full_default(self.root))
        chat_policy.set_default(self.root, "full")
        self.assertTrue(chat_policy.full_default(self.root))
        other = self.home / "other"
        self.assertFalse(chat_policy.full_default(other))
        policy, _ = chat_policy._policy_file(self.root)
        other_file, _ = chat_policy._policy_file(other)
        other_file.write_bytes(policy.read_bytes())
        self.assertFalse(chat_policy.full_default(other))
        self.assertFalse(list(self.root.iterdir()))
        if os.name != "nt":
            policy.chmod(0o666)
            self.assertFalse(chat_policy.full_default(self.root))
        policy.write_text("{}", encoding="utf8")
        self.assertFalse(chat_policy.full_default(self.root))
        chat_policy.set_default(self.root, "read")
        self.assertFalse(chat_policy.full_default(self.root))

    def test_cold_history_does_not_block_info_or_duplicate_reads(self):
        hub = self.start(True)
        release = threading.Event()
        req = dict(action="history", id=self.uid, before=24, asyncHistory=True, revision="a" * 24)
        reads = []

        def slow_read(uid, before, revision):
            reads.append((uid, before, revision))
            release.wait(10)
            return dict(messages=[], before=12, revision=revision)

        with patch.object(hub, "_history_page", slow_read):
            try:
                self.assertEqual(hub.dispatch(req), {"historyLoading": True})
                self.assertTrue(hub.dispatch(dict(action="info"))["fullAccessDefault"])
                self.assertEqual(hub.dispatch(req), {"historyLoading": True})
            finally:
                release.set()
            end = time.monotonic() + 5
            while time.monotonic() < end:
                result = hub.dispatch(req)
                if not result.get("historyLoading"):
                    break
            self.assertEqual(result["before"], 12)
            self.assertEqual(reads, [(self.uid, 24, req["revision"])])
            self.assertFalse(hub.history_reads)
            self.assertFalse(self.calls)

    def test_async_history_validates_and_propagates_missing_source(self):
        hub = self.start(True)
        req = dict(action="history", id=self.uid, asyncHistory=True)
        self.assertIn("error", hub.dispatch(dict(req, before=-1)))
        with patch.object(hub, "_source", side_effect=chat.ChatError("missing")):
            self.assertEqual(hub.dispatch(req), {"error": "missing"})
        self.assertFalse(hub.history_reads)

    def test_started_tool_survives_poll_without_events(self):
        def runner(provider, executable, cwd, home, uid, prompt, emit, stop, **kw):
            emit("session", self.uid)
            emit("event", dict(id="test", kind="command", title="Bash", status="done"))
            raise RuntimeError("post-command failure")
        hub = self.start(True)
        hub.runner = runner
        req = self.send(provider="claude")
        result = self.result(hub, req)
        self.assertEqual(result["state"], "error")
        self.assertTrue(result["toolStarted"])
        job = hub.dispatch(dict(action="poll", requestId=req["requestId"], updates=result["updates"]))["job"]
        self.assertNotIn("events", job)
        self.assertTrue(job["toolStarted"])
        self.assertEqual(job["session"], self.uid)

    def test_browser_cannot_enable_policy(self):
        hub = self.start(False)
        for extra in ({}, {"fullAccessDefault": True}, {"persistent_full": True}, {"useUnlock": True}):
            self.assertIn("error", hub.dispatch(self.send(**extra)))
        self.assertFalse(self.calls)
        self.assertFalse(hub.dispatch({"action": "info"})["fullAccessDefault"])

    def test_full_without_otp_lower_mode_and_replay(self):
        hub = self.start(True)
        self.assertTrue(hub.dispatch({"action": "info"})["fullAccessDefault"])
        self.assertTrue(hub.dispatch({"action": "otpStatus"})["fullAccessDefault"])
        for provider in ("claude", "codex"):
            req = self.send(provider=provider)
            self.assertEqual(self.result(hub, req)["state"], "done")
            self.assertIn("error", hub.dispatch(req))
            self.assertEqual(self.calls[-1], (provider, None, "full", provider == "codex", False))
        self.assertEqual(self.result(hub, self.send(options={"permission": "read"}))["state"], "done")
        self.assertEqual(self.calls[-1], ("codex", None, "read", False, False))
        for extra in (dict(parent=self.uid), dict(otp="123456"), dict(useUnlock=True),
                      dict(forkFromLocked=True, forkRequestId=str(uuid4()))):
            self.assertIn("error", hub.dispatch(self.send(**extra)))
        self.assertEqual(len(self.calls), 3)
        self.assertFalse(hub.dispatch({"action": "folderStatus"}).get("folderSeconds"))

    def test_locked_codex_offers_only_one_explicit_fork(self):
        hub = self.start(True)
        self.blocked = True
        self.enterContext(patch.object(hub, "_source", return_value=("codex", (), self.root, "v", "")))
        self.assertTrue(hub.dispatch(dict(action="history", id=self.uid, revision="v"))["fullAccessDefault"])
        first = self.send(id=self.uid, revision="v")
        denied = self.result(hub, first)
        self.assertTrue(denied["canFork"])
        self.assertEqual(denied["session"], self.uid)
        fork = self.send(id=self.uid, revision="v", forkFromLocked=True, forkRequestId=first["requestId"])
        for bad in (dict(text="changed"), dict(id=str(uuid4())), dict(forkRequestId=str(uuid4())),
                    dict(revision="stale"), dict(options={"permission": "read"})):
            self.assertIn("error", hub.dispatch(dict(fork, **bad)))
        self.assertEqual(len(self.calls), 1)
        job = self.result(hub, fork)
        self.assertEqual((job["state"], job["forkedFrom"], job["session"]), ("done", self.uid, self.branch))
        self.assertIn("error", hub.dispatch(dict(fork, requestId=str(uuid4()))))
        self.assertEqual(len(self.calls), 2)
        self.assertTrue(self.calls[-1][-1])
