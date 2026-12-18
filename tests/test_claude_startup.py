"""Claude startup sequencing. Use synthetic records and isolated subprocesses only."""
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sessionmap import claude_chat as cc


UID = "61510294-14c6-400a-917e-36a604d43b8d"
ACK = dict(type="control_response", response=dict(subtype="success", request_id="monitor-init"))
INIT = dict(type="system", subtype="init", session_id=UID, tools=["Read"],
            permissionMode="dontAsk", mcp_servers=[])
DONE = dict(type="result", subtype="success", session_id=UID, result="OK")
UI = dict(type="system", subtype="ui_invalidate", event="ui.render", session_id=UID)
STATUS = dict(type="system", subtype="status", status=None, session_id=UID)


def lines(*rows):
    return StringIO("".join(json.dumps(row) + "\n" for row in rows))


class ClaudeStartupTest(unittest.TestCase):
    def setUp(self):
        self.stop = threading.Event()
        self.events = []
        self.emit = lambda *e: self.events.append(e)

    def test_new_and_resumed_turn_accept_passive_metadata_around_ack_once(self):
        for uid in (None, UID):
            with self.subTest(resume=bool(uid)):
                self.events.clear()
                process = SimpleNamespace(stdin=StringIO(), stdout=lines(
                    UI, {"type": "keep_alive"}, ACK, STATUS, UI,
                    dict(type="rate_limit_event", rate_limit_info={"status": "allowed"}),
                    INIT, DONE))
                cc._initialize(process, uid, "sample", [], self.stop)
                sent = [json.loads(s) for s in process.stdin.getvalue().splitlines()]
                self.assertEqual([r["type"] for r in sent], ["control_request", "user"])
                self.assertEqual(sent[1]["session_id"], uid or "")
                self.assertEqual(cc._stream(process.stdout, uid, self.emit, self.stop), "OK")
                self.assertEqual(self.events, [("session", UID)])

    def test_passive_messages_do_not_replace_ack_or_send_a_prompt(self):
        for rows in ([UI], [UI, INIT], [dict(ACK, response=dict(subtype="success", request_id="other"))],
                     [UI, dict(type="control_request", request={"subtype": "can_use_tool"}), ACK],
                     [dict(STATUS, prevent_continuation=True), ACK], [UI] * 65 + [ACK]):
            process = SimpleNamespace(stdin=StringIO(), stdout=lines(*rows))
            with self.assertRaises(cc._Diagnostic):
                cc._initialize(process, UID, "sample", [], self.stop)
            self.assertEqual(json.loads(process.stdin.getvalue()), cc._INIT)

    def test_no_delivery_after_cancel(self):
        self.stop.set()
        process = SimpleNamespace(stdin=StringIO(), stdout=lines(UI, ACK))
        cc._initialize(process, UID, "sample", [], self.stop)
        self.assertEqual(json.loads(process.stdin.getvalue()), cc._INIT)

    def test_passive_messages_do_not_confirm_session_or_enable_tools(self):
        for invalid in (dict(INIT, session_id="0" * 36), dict(INIT, tools=["Write"]),
                        dict(INIT, permissionMode="bypassPermissions"), dict(INIT, mcp_servers=["fixture"]),
                        dict(type="system", subtype="hook_started"), dict(type="assistant"),
                        dict(UI, is_error=True), dict(type="control_request"), DONE):
            with self.assertRaises(cc._Diagnostic):
                cc._stream(lines(UI, STATUS, invalid, INIT, DONE), UID, self.emit, self.stop)
            self.assertEqual(self.events, [])
        with self.assertRaises(cc._Diagnostic):
            cc._stream(lines(*([STATUS] * 65), INIT, DONE), UID, self.emit, self.stop)

    def test_error_before_or_after_ack_never_echoes_account_or_path(self):
        for error, category in (("No conversation found with session ID:", "không tìm thấy phiên"),
                                ("This session was started with", "Tài khoản hiện tại"),
                                ("authentication_error", "xác thực"),
                                ("rate_limit_error", "hạn mức")):
            error += " private-fixture"
            for row in (dict(type="result", subtype="error_during_execution", is_error=True, errors=[error]),
                        dict(type="control_response", response=dict(subtype="error", error=error))):
                process = SimpleNamespace(stdin=StringIO(), stdout=lines(UI, row, ACK))
                with self.assertRaisesRegex(cc._Diagnostic, category) as caught:
                    cc._initialize(process, UID, "sample", [], self.stop)
                self.assertEqual(json.loads(process.stdin.getvalue()), cc._INIT)
                self.assertNotIn("private-fixture", str(caught.exception))
                with self.assertRaisesRegex(cc._Diagnostic, category) as caught:
                    cc._stream(lines(STATUS, row), UID, self.emit, self.stop)
                self.assertNotIn("private-fixture", str(caught.exception))
                self.assertEqual(self.events, [])

    def test_stalled_cli_is_stopped_and_never_relaunched(self):
        popen = subprocess.Popen
        def start(cmd, **opts):
            return popen([sys.executable, "-I", "-S", "-c", "import time; time.sleep(10)"], **opts)
        with tempfile.TemporaryDirectory() as directory, patch.object(cc, "_STARTUP_SECONDS", .1), \
                patch.object(cc.subprocess, "Popen", side_effect=start) as launch:
            with self.assertRaisesRegex(RuntimeError, "quá lâu"):
                cc.run("claude", Path(directory), Path(directory), UID, "sample", self.emit, self.stop,
                       options={"permission": "edit"})
            launch.assert_called_once()
            self.assertEqual(self.events, [])
