"""CC Auto routing contract. All policy probes and Claude streams stay in memory."""
from contextlib import nullcontext
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sessionmap import claude_chat as cc


EXE = "Cc-Account.EXE"
UID = "61510294-14c6-400a-917e-36a604d43b8d"
PRIVATE = "private-alias-42"
FORK = dict(mode="native_fork", automatic=False, autoFork=True)
STATUS = [EXE, "session-routing", "status"]
INSPECT = [EXE, "session-routing", "inspect", UID]
HOME = Path("synthetic-home")


class CCAutoRoutingTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(cc.os, "environ", {}))
        self.probe = self.enterContext(patch.object(cc.subprocess, "run"))
        self.launch = self.enterContext(patch.object(cc.subprocess, "Popen"))
        self.enterContext(patch.object(cc, "_tree", return_value=nullcontext(lambda: None)))
        self.events = []

    def responses(self, *rows):
        self.probe.reset_mock()
        self.probe.side_effect = [
            row if isinstance(row, Exception) else subprocess.CompletedProcess(
                [], 0, row if isinstance(row, bytes) else json.dumps(row).encode())
            for row in rows
        ]

    def assert_probes(self, *expected):
        self.assertEqual([c.args[0] for c in self.probe.call_args_list], list(expected))
        for call in self.probe.call_args_list:
            self.assertEqual(call.kwargs["stdin"], subprocess.DEVNULL)
            self.assertEqual(call.kwargs["stderr"], subprocess.DEVNULL)
            self.assertTrue(call.kwargs["check"])
            self.assertGreater(call.kwargs["timeout"], 0)

    def test_new_session_uses_auto_but_resume_requires_matching_owner(self):
        self.responses(FORK)
        self.assertEqual(cc._launcher(EXE, {}, HOME), [EXE, "run", "auto"])
        self.assert_probes(STATUS)
        for profile in ("default", "team_2-work"):
            with self.subTest(profile=profile):
                self.responses(FORK, dict(status="matched", profile=profile))
                self.assertEqual(cc._launcher(EXE, {}, HOME, UID), [EXE, "run", profile])
                self.assert_probes(STATUS, INSPECT)

    def test_shell_selection_precedes_routing_even_on_resume(self):
        for key in ("CC_AUTO_TERMINAL_ID", "CLAUDE_CONFIG_DIR"):
            with self.subTest(key=key):
                env = {key: PRIVATE}
                self.assertEqual(cc._launcher(EXE, env, HOME, UID), [EXE, "terminal"])
                self.assertEqual(env, {key: PRIVATE})
                self.probe.assert_not_called()

    def test_inconsistent_or_unconfirmed_fork_policy_never_inspects_or_launches(self):
        for policy in (dict(FORK, automatic=True), dict(FORK, automatic=0),
                       dict(FORK, autoFork=False), dict(FORK, autoFork=1),
                       dict(mode="native_fork", automatic=False)):
            for session in (None, UID):
                with self.subTest(policy=policy, session=session):
                    self.responses(policy)
                    with self.assertRaises(RuntimeError):
                        cc._launcher(EXE, {}, HOME, session)
                    self.assert_probes(STATUS)

    def test_invalid_session_id_never_reaches_inspect(self):
        for uid in ("", "--aliases", UID + "\n", [UID]):
            with self.subTest(uid=uid):
                self.responses(FORK)
                with self.assertRaises(RuntimeError):
                    cc._launcher(EXE, {}, HOME, uid)
                self.assert_probes(STATUS)

    def turn(self):
        cc.run(EXE, HOME, HOME, UID, "sample", lambda *e: self.events.append(e),
               threading.Event(), options={"permission": "read"})

    def test_owner_errors_bad_aliases_and_inspection_failures_never_send_or_retry(self):
        errors = [dict(status=status, profile=PRIVATE) for status in
                  ("owner_conflict", "owner_not_found", "profile_unavailable", "unreadable", "unknown")]
        errors += [dict(status="matched", profile=p, aliases=[PRIVATE]) for p in
                   ("auto", "AUTO", "--allow-account-switch", "../" + PRIVATE, "a b", "nul",
                    "a" * 65, "", None, [PRIVATE])]
        errors += [dict(status="matched", aliases=[PRIVATE]), [], PRIVATE.encode(),
                   subprocess.TimeoutExpired(INSPECT, 5, output=PRIVATE.encode()),
                   subprocess.CalledProcessError(1, INSPECT, stderr=PRIVATE.encode())]
        for index, error in enumerate(errors):
            with self.subTest(case=index):
                self.responses(FORK, error)
                with self.assertRaises(RuntimeError) as caught:
                    self.turn()
                self.assertNotIn(PRIVATE, str(caught.exception))
                self.assert_probes(STATUS, INSPECT)
                self.launch.assert_not_called()
                self.assertEqual(self.events, [])

    def prepare_turn(self, *rows):
        self.responses(FORK, dict(status="matched", profile=PRIVATE))
        self.stdin = Mock()
        stream = StringIO("".join(json.dumps(row) + "\n" for row in rows))

        def spawn(command, **options):
            self.assert_probes(STATUS, INSPECT)
            return nullcontext(SimpleNamespace(
                stdin=self.stdin, stdout=stream, wait=lambda timeout: 0, poll=lambda: 0))

        self.launch.side_effect = spawn

    def assert_one_resume(self):
        self.assert_probes(STATUS, INSPECT)
        self.launch.assert_called_once()
        cmd = self.launch.call_args.args[0]
        self.assertEqual(cmd[:4], [EXE, "run", PRIVATE, "-p"])
        self.assertEqual(cmd[-2:], ["--resume", UID])
        self.assertNotIn("--allow-account-switch", cmd)
        self.assertNotIn("sample", cmd)
        self.assertFalse(self.launch.call_args.kwargs["shell"])
        self.stdin.write.assert_called_once_with("sample")
        self.assertNotIn(PRIVATE, repr(self.events))

    def test_run_passes_resume_uuid_to_inspect_and_starts_exactly_one_matching_turn(self):
        self.prepare_turn(dict(type="system", subtype="init", session_id=UID, tools=["Read"],
                               permissionMode="dontAsk", mcp_servers=[]),
                          dict(type="result", subtype="success", session_id=UID, result="OK"))
        self.turn()
        self.assert_one_resume()
        self.assertEqual(self.events, [("session", UID), ("answer", "OK")])

    def test_full_access_resumes_original_profile_and_waits_for_handshake(self):
        from sessionmap.chat_policy import workspace_grant
        cwd = Path.cwd()
        grant = workspace_grant(cwd, "claude", cwd, UID)
        self.prepare_turn(
            dict(type="control_response", response=dict(subtype="success", request_id="monitor-init")),
            dict(type="system", subtype="init", session_id=UID, tools=["Read"],
                 permissionMode="bypassPermissions", mcp_servers=[]),
            dict(type="result", subtype="success", session_id=UID, result="OK"))
        cc.run(EXE, cwd, HOME, UID, "sample", lambda *e: self.events.append(e),
               threading.Event(), options={"permission": "full"}, grant=grant)
        self.assert_probes(STATUS, INSPECT)
        self.launch.assert_called_once()
        cmd = self.launch.call_args.args[0]
        self.assertEqual(cmd[:4], [EXE, "run", PRIVATE, "-p"])
        self.assertEqual(cmd[-2:], ["--resume", UID])
        self.assertNotIn("--allow-account-switch", cmd)
        self.assertIn("bypassPermissions", cmd)
        init, message = [json.loads(c.args[0]) for c in self.stdin.write.call_args_list]
        self.assertEqual(init["request_id"], "monitor-init")
        self.assertEqual((message["session_id"], message["message"]["content"]), (UID, "sample"))
        self.assertIn(("answer", "OK"), self.events)

    def test_native_rejection_never_replays_with_another_account_or_discloses_alias(self):
        self.prepare_turn(dict(type="result", subtype="error_during_execution", is_error=True,
                               errors=["This session was started with " + PRIVATE + " --allow-account-switch"]))
        with self.assertRaises(RuntimeError) as caught:
            self.turn()
        self.assertNotIn(PRIVATE, str(caught.exception))
        self.assert_one_resume()
        self.assertEqual(self.events, [])
