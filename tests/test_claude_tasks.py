"""Synthetic Claude Code 2.1.358 event sequences. No credentials or network."""
from io import StringIO
import json
from pathlib import Path
import sys
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sessionmap import claude_chat as cc

SID = "d10bfeca-ef44-47e9-80c7-be7f2a084a3e"
INIT = dict(type="system", subtype="init", tools=["Task", "Read", "Bash", "ToolSearch"],
            permissionMode="bypassPermissions", mcp_servers=[])
DONE = dict(type="result", subtype="success", result_index=0, result="initial")
FOLLOW = dict(DONE, result="continued", result_index=1,
              origin=dict(kind="task-notification", producer="session-task", runId="run-1"))
START = dict(type="system", subtype="task_started", task_id="child1",
             tool_use_id="call1", run_id="run-1", is_backgrounded=True)
NOTIFY = dict(START, subtype="task_notification", status="completed")
CHILD = dict(type="assistant", agent_id="child1", parent_tool_use_id="call1",
             message=dict(role="assistant", content=[dict(type="text", text="private-child")]))

def proposal(name="Agent"):
    block = dict(type="tool_use", name=name, id="call1", input={})
    return [dict(type="stream_event", event=dict(type="content_block_start", index=0, content_block=block)),
            dict(type="assistant", message=dict(role="assistant", content=[
                dict(block, input=dict(description="test", prompt="private-instructions"))]))]

def denial(name, disabled=False, wrong=False):
    error = f"Error: No such tool available: {name}"
    if disabled:
        error += f". {name} is disabled for this session, in subagents as well as here."
    block = dict(type="tool_result", tool_use_id="call1", is_error=True,
                 content=f"<tool_use_error>{error}</tool_use_error>")
    return dict(type="user", message=dict(role="user", content=[block]),
                tool_use_result="unexpected" if wrong else error,
                tool_result_meta=[dict(id="call1", call_ended="target_unavailable")])


class TestClaudeTasks(unittest.TestCase):
    def stream(self, *rows, mode="full"):
        self.events = []
        def emit(kind, payload):
            self.events.append((kind, payload))
        stop = threading.Event()
        host = cc._Host(StringIO(), Path.cwd(), mode, cc._flags({"permission": mode})[1], emit, stop)
        return cc._stream((json.dumps({"session_id": SID, **row}) for row in rows), SID, emit, stop, host)

    def test_new_tools_are_full_only(self):
        for mode in ("read", "plan", "ask", "edit", "full"):
            _, allowed, command = cc._flags(dict(permission=mode))
            self.assertEqual(allowed, set(command[command.index("--tools") + 1].split(",")))
            if mode == "full":
                self.assertTrue({"Agent", "Task", "TaskOutput", "ToolSearch"} <= allowed)
            else:
                self.assertFalse(allowed & cc._TASK_TOOLS)
            self.assertIn("--safe-mode", command)
            self.assertIn("--strict-mcp-config", command)

    def test_foreground_child_cannot_replace_parent_output(self):
        for alias in ("Agent", "Task"):
            value = self.stream(INIT, *proposal(alias), START, CHILD, NOTIFY, DONE)
            self.assertEqual(value, "initial")
            self.assertNotIn("private-", repr(self.events))

    def test_background_both_result_orders_are_one_turn(self):
        for tail in ([DONE, CHILD, NOTIFY, INIT, FOLLOW], [CHILD, NOTIFY, INIT, DONE, FOLLOW]):
            self.assertEqual(self.stream(INIT, *proposal(), START, *tail), "continued")
            self.assertEqual(sum(k == "session" for k, _ in self.events), 1)
            self.assertNotIn("private-", repr(self.events))

    def test_unlinked_session_notifications_or_permissions_are_rejected(self):
        for tail in ([dict(CHILD, agent_id="child2")], [dict(CHILD, parent_tool_use_id="foreign")],
                     [dict(CHILD, type="control_request")], [dict(CHILD, type="result")],
                     [dict(CHILD, session_id="wrong")], [INIT], [NOTIFY, dict(INIT, permissionMode="default")],
                     [NOTIFY, dict(INIT, tools=["Bash"])], [DONE, NOTIFY, INIT, dict(FOLLOW, origin={})],
                     [DONE, NOTIFY, INIT, dict(FOLLOW, result_index=7)],
                     [DONE, NOTIFY, INIT, dict(FOLLOW, origin=dict(FOLLOW["origin"], runId="wrong"))],
                     [DONE, NOTIFY, INIT, FOLLOW, NOTIFY, INIT, FOLLOW], [DONE, DONE]):
            with self.subTest(tail=tail), self.assertRaises(cc._Diagnostic):
                self.stream(INIT, *proposal(), START, *tail)

    def test_private_child_progress_and_late_requests_never_enter_chat(self):
        fake = dict(NOTIFY, summary="private-summary", task_id="other")
        self.assertEqual(self.stream(INIT, *proposal(), START, fake, DONE), "initial")
        self.assertNotIn("private-summary", repr(self.events))
        for tail in ([dict(CHILD, parent_tool_use_id=None)],
                     [DONE, NOTIFY, INIT, dict(type="control_request", request_id="late", request=dict(
                         subtype="can_use_tool", tool_name="Bash", input=dict(command="private-command")))]):
            with self.assertRaises(cc._Diagnostic):
                self.stream(INIT, *proposal(), START, *tail)
            self.assertNotIn("request", [k for k, _ in self.events])
            self.assertNotIn("private-", repr(self.events))

    def test_two_shells_and_repeated_long_tool_heartbeats(self):
        def shell(ref):
            return dict(type="assistant", message=dict(role="assistant", content=[
                dict(type="tool_use", id=ref, name="Bash", input=dict(command="test"))]))

        def result(ref):
            return dict(type="user", message=dict(role="user", content=[
                dict(type="tool_result", tool_use_id=ref, content="ok")]))

        def beat(index, seconds):
            return dict(type="tool_progress", tool_name="Bash", tool_use_id=f"b-heartbeat-{index}",
                        parent_tool_use_id="b", elapsed_time_seconds=seconds, heartbeat=True,
                        description="private-progress")

        first = dict(START, tool_use_id="a", task_type="local_bash", is_backgrounded=False)
        second = dict(first, tool_use_id="b", run_id="run-2", task_id="child2")
        before = [shell("a"), first, dict(first, subtype="task_notification", status="completed"),
                  result("a"), shell("b"), second]
        after = [dict(second, subtype="task_notification", status="completed"), result("b"), DONE]
        beats = [beat(0, 30), beat(1, 59), beat(2, 90)]
        self.assertEqual(self.stream(INIT, *before, *beats, *after), "initial")
        self.assertEqual([(v["id"], v["status"]) for k, v in self.events if k == "event"],
                         [("a", "running"), ("a", "done"), ("b", "running"), ("b", "done")])
        self.assertNotIn("private-progress", repr(self.events))
        for mode in ("ask", "edit"):
            setup = dict(INIT, tools=["Bash"], permissionMode=cc._MODES[mode])
            self.assertEqual(self.stream(setup, shell("b"), *beats, result("b"), DONE, mode=mode), "initial")
            self.assertNotIn("private-progress", repr(self.events))
        for bad in (dict(session_id="wrong"), dict(parent_tool_use_id="other"), dict(parent_tool_use_id="a"),
                    dict(tool_name="Write"), dict(isReplay=True), dict(request={"subtype":"can_use_tool"}),
                    dict(permission_denials=[1]), dict(result="untrusted"), dict(agent_id="unknown")):
            with self.subTest(bad=bad), self.assertRaises(cc._Diagnostic):
                self.stream(INIT, *before, dict(beats[0], **bad), *after)
            self.assertNotIn("private-progress", repr(self.events))
        with self.assertRaises(cc._Diagnostic):
            self.stream(INIT, *before, *beats)

    def test_only_native_denial_may_continue(self):
        for name, disabled in (("TaskOutput", False), ("TodoWrite", True), ("UnknownTest", False)):
            self.assertEqual(self.stream(INIT, *proposal(name), denial(name, disabled), DONE), "initial")
            self.assertEqual([k for k, _ in self.events], ["session", "event"])
            self.assertEqual(self.events[-1][1]["kind"], "notice")
            self.assertNotIn("private-", repr(self.events))
            for bad in ([], [denial(name, wrong=True)], [dict(denial(name), isReplay=True)],
                        [dict(denial(name), tool_result_meta=[dict(id="call1", call_ended="executed")])]):
                with self.assertRaises(cc._Diagnostic):
                    self.stream(INIT, *proposal(name), *bad, DONE)
