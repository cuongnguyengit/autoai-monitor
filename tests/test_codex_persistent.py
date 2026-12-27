"""Persistent full access and explicitly requested forks, with a fake native transport."""
import contextlib
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sessionmap import codex_chat as cc


SOURCE = "10f64ab1-cb40-4f62-882e-a3494c8bb914"
FORK = "82c82e43-aa83-468a-9be0-47a0980273ac"


class PersistentFullTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.calls, self.events, self.inputs = [], [], []
        self.opts = {"permission": "full"}
        self.busy = self.active = self.late = False
        self.fork_overrides = {}
        self.profile_enabled = True

    def rpc(self, method, params):
        self.calls.append((method, params))
        if method == "permissionProfile/list":
            return {"data": [{"id": ":danger-full-access", "allowed": self.profile_enabled}]}
        if method == "config/read":
            return {"config": {}}
        if method == "thread/resume" and self.busy:
            raise cc._Failure(cc._diagnosis({"message": "already has an active writer"}))
        thread = dict(id=SOURCE, cwd=str(self.root), status={"type": "idle"}, ephemeral=False)
        if method == "thread/read":
            thread["status"]["type"] = "active" if self.active else "notLoaded"
            return {"thread": thread}
        if method == "thread/fork":
            thread.update(id=FORK, forkedFromId=SOURCE, ephemeral=params["ephemeral"])
            thread.update(self.fork_overrides)
        return dict(cc._POLICY, thread=thread, cwd=str(self.root), sandbox={"type": "dangerFullAccess"})

    def run_turn(self, session=SOURCE, *, fork=False, persistent=True):
        def emit(*event):
            self.events.append(event)

        @contextlib.contextmanager
        def transport(*a, **kw):
            client = object.__new__(cc._Client)
            client.cwd, client.mode = self.root, "full"
            client.options, client.selection = self.opts, {}
            client.artifact = client.comment_only = False
            client.emit, client.call = emit, self.rpc

            def send(prompt, images):
                self.inputs.append((client.uid, prompt, client.policy))
                if self.late:
                    raise cc._Failure(cc._BUSY)

            client.chat = send
            yield client

        with patch.object(cc, "_server", transport):
            cc.run("fixture", self.root, self.root, session, "test", emit, threading.Event(),
                   options=self.opts, persistent_full=persistent, fork_from_locked=fork)

    def test_persistent_full_creates_then_resumes_real_id(self):
        self.run_turn(None)
        self.run_turn()
        methods = dict(self.calls)
        self.assertFalse(methods["thread/start"]["ephemeral"])
        self.assertEqual(methods["thread/resume"]["threadId"], SOURCE)
        self.assertNotIn("thread/fork", methods)
        self.assertEqual(self.events, [("session", SOURCE)] * 2)
        self.assertEqual(self.inputs, [(SOURCE, "test", {"type": "dangerFullAccess"})] * 2)

    def test_busy_does_not_send_fork_or_retry(self):
        self.busy = True
        with self.assertRaises(cc.WriterBusy):
            self.run_turn()
        self.assertFalse(self.inputs or self.events)
        self.assertNotIn("thread/fork", dict(self.calls))

    def test_only_explicit_fork_has_new_id(self):
        self.active = True
        with self.assertRaises(cc.WriterBusy):
            self.run_turn()
        self.run_turn(fork=True)
        methods = dict(self.calls)
        self.assertNotIn("thread/resume", methods)
        self.assertEqual(methods["thread/fork"]["threadId"], SOURCE)
        self.assertFalse(methods["thread/fork"]["ephemeral"])
        self.assertEqual(self.inputs, [(FORK, "test", {"type": "dangerFullAccess"})])
        self.assertEqual(self.events, [("fork", FORK)])

    def test_unconfirmed_fork_never_receives_prompt(self):
        for bad in (dict(id=SOURCE), dict(forkedFromId=None), dict(ephemeral=True),
                    dict(cwd=str(self.root.parent)), dict(parentThreadId=SOURCE), dict(status={"type": "active"})):
            self.fork_overrides = bad
            with self.assertRaises(RuntimeError):
                self.run_turn(fork=True)
        self.assertFalse(self.inputs or self.events)

    def test_browser_options_cannot_request_a_persistent_fork(self):
        self.opts.update(persistent_full=True, fork_from_locked=True)
        self.run_turn(persistent=False)
        self.assertTrue(dict(self.calls)["thread/fork"]["ephemeral"])
        self.assertFalse(self.events)
        with self.assertRaises(RuntimeError):
            self.run_turn(persistent=False, fork=True)
        with self.assertRaises(RuntimeError):
            self.run_turn(None, fork=True)

    def test_late_conflict_is_not_retryable(self):
        self.late = True
        with self.assertRaises(RuntimeError) as exc:
            self.run_turn()
        self.assertNotIsInstance(exc.exception, cc.WriterBusy)
        self.assertEqual(len(self.inputs), 1)

    def test_profile_and_grant_are_still_required(self):
        self.profile_enabled = False
        with self.assertRaises(RuntimeError):
            self.run_turn()
        self.assertFalse(self.inputs)
        with patch.object(cc.subprocess, "Popen") as launch, self.assertRaises(RuntimeError):
            cc.run("fixture", self.root, self.root, SOURCE, "test", lambda *_: None, threading.Event(),
                   options=self.opts, persistent_full=True)
        launch.assert_not_called()
