"""Exercise Codex Desktop's nested coworker commands using only local fixtures."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sessionmap import claude, codex
from sessionmap.index import build, normalize


T = 1_800_000_000_000
ROOT = "10000000-1111-4111-8111-111111111111"
OTHER = "20000000-2222-4222-8222-222222222222"
CHILD = "30000000-3333-4333-8333-333333333333"
SCRIPT = "python C:/fixture/skills/claude-coworker/scripts/cc_cowork.py"
ASK = SCRIPT + ' ask --mode edit --name Example "PRIVATE_TASK"'
RESUME = SCRIPT + f' ask --mode edit --resume {CHILD} "PRIVATE_FOLLOWUP"'


def receipt(n=1):
    return json.dumps(dict(job_id=f"20260101-000000-{n:06x}", ok=True, session_id=CHILD,
                           profile="PRIVATE_ACCOUNT", mode="edit", cwd="C:/PRIVATE_FOLDER",
                           result=f"PRIVATE_ANSWER {OTHER}", exit_code=0, num_turns=2,
                           wall_s=75.1, permission_denials=[]), indent=2)


def parse(reader, uid, rows):
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / f"{uid}.jsonl"
        path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf8")
        return normalize(reader.parse(path))


def caller(*calls, uid=ROOT):
    rows = [dict(type="session_meta", timestamp=T, payload=dict(id=uid, cwd="C:/fixture"))]
    for i, (command, output) in enumerate(calls):
        start = T + i * 100_000
        turn = f"t{i}"

        def row(kind, ms, **payload):
            stream = "response_item" if "call" in kind else "event_msg"
            rows.append(dict(type=stream, timestamp=start+ms,
                             payload=dict(type=kind, turn_id=turn, **payload)))

        row("task_started", 0)
        rows.append(dict(type="token_usage_record", timestamp=start+100,
                         payload=dict(turn_id=turn, response_id=f"r{i}", usage=dict(total_tokens=10))))
        # The JS exec has yielded and a different tool is pending by the time
        # the nested shell completes. Only the shell contains the final receipt.
        row("custom_tool_call", 200, name="exec", call_id=f"outer{i}", input="PRIVATE_SCRIPT")
        row("custom_tool_call_output", 10200, call_id=f"outer{i}", output="Script running with cell ID 1")
        row("function_call", 11000, name="wait", call_id=f"wait{i}", arguments='{"cell_id":"1"}')
        row("item_completed", 76000, started_at_ms=start+500, completed_at_ms=start+75900,
            item=dict(type="CommandExecution", id=f"exec-{i}", exit_code=0,
                      command=[r"C:\Program Files\PowerShell\7\pwsh.exe", "-Command", command],
                      aggregated_output=output))
        row("function_call_output", 76100, call_id=f"wait{i}", output="PRIVATE_OTHER_OUTPUT")
        row("task_complete", 77000)
    return parse(codex, uid, rows)


def child(first=T+4000):
    rows = []
    for i, start in enumerate((first, T+104000)):
        rows.extend([
            dict(type="user", timestamp=start, cwd="C:/fixture", message=dict(content="PRIVATE_USER")),
            dict(type="api-request", id=f"api{i}", timestamp=start+100),
            dict(type="assistant", timestamp=start+70000, requestRef=f"api{i}",
                 message=dict(id=f"m{i}", model="test", content=[], stop_reason="end_turn",
                              usage=dict(input_tokens=5, output_tokens=2))),
        ])
    return parse(claude, CHILD, rows)


class CoworkerMapTests(unittest.TestCase):
    def test_launch_then_resume_preserves_one_child(self):
        parent = caller((ASK, receipt()), (RESUME, receipt(2)))
        agent = child()
        for records in ([parent, agent], [agent, parent]):
            sessions, traces = build(records, {ROOT, CHILD})
            self.assertEqual(set(traces), {ROOT})
            summary, = sessions
            self.assertEqual(summary["cliCalls"], {"codex": 2})
            self.assertEqual((summary["total"], summary["count"], summary["unresolved"]), (34, 2, 0))
            self.assertEqual(summary["ms"], 154000)  # Both child spans fall within the parent turns.
            main, nested = traces[ROOT]["nodes"]
            self.assertEqual((nested["id"], nested["parent"], len(nested["turns"])), (CHILD, ROOT, 2))
            for i, turn in enumerate(main["turns"]):
                call, = [e for e in turn["events"] if e["kind"] == "bridge"]
                self.assertEqual((call["name"], call["target"], call.get("viaExec")), ("claude", CHILD, True))
                self.assertEqual(bool(call.get("reused")), i == 1)
                self.assertEqual((call["start"], call["end"]), (T+i*100000+500, T+i*100000+75900))
                self.assertNotIn("ref", call)
            wire = json.dumps([sessions, traces])
            for marker in ("PRIVATE_", "cc_cowork.py", "20260101-000000-", OTHER):
                self.assertNotIn(marker, wire)

    def test_direct_and_nested_exec_command_receipts_describe_one_launch(self):
        rows = [
            dict(type="session_meta", timestamp=T, payload=dict(id=ROOT, cwd="C:/fixture")),
            dict(type="event_msg", timestamp=T, payload=dict(type="task_started", turn_id="t1")),
            dict(type="response_item", timestamp=T+200, payload=dict(
                type="function_call", name="exec_command", call_id="outer", arguments=json.dumps({"cmd": ASK}))),
            dict(type="event_msg", timestamp=T+76000, payload=dict(
                type="item_completed", started_at_ms=T+500, completed_at_ms=T+75900,
                item=dict(type="CommandExecution", id="exec-1", exit_code=0,
                          command=["pwsh.exe", "-Command", ASK], aggregated_output=receipt()))),
            dict(type="response_item", timestamp=T+76100, payload=dict(
                type="function_call_output", call_id="outer", output=receipt())),
            dict(type="event_msg", timestamp=T+77000, payload=dict(type="task_complete", turn_id="t1")),
        ]
        parent = parse(codex, ROOT, rows)
        events = parent["turns"][0]["events"]
        self.assertEqual(len(events), 1)
        self.assertEqual((events[0]["kind"], events[0]["target"]), ("bridge", CHILD))
        self.assertEqual((events[0]["start"], events[0]["end"]), (T+500, T+75900))

    def test_older_or_resume_only_session_remains_a_reference(self):
        for command, first in ((ASK, T-60000), (RESUME, T+4000)):
            with self.subTest(command=command):
                source = caller((command, receipt()))
                summaries, traces = build([source, child(first)], {ROOT, CHILD})
                self.assertEqual(set(traces), {ROOT, CHILD})
                self.assertEqual(sum(s["total"] for s in summaries), 24)
                self.assertEqual(traces[ROOT]["summary"].get("links"),
                                 [{"from": ROOT, "root": CHILD, "target": CHILD}])

    def test_two_claimants_cannot_merge_the_same_child(self):
        a = caller((ASK, receipt()))
        b = caller((ASK, receipt(2)), uid=OTHER)
        agent = child()
        for records in ([a, b, agent], [agent, b, a]):
            summaries, traces = build(records, {ROOT, OTHER, CHILD})
            self.assertEqual(set(traces), {ROOT, OTHER, CHILD})
            self.assertEqual(sum(s["total"] for s in summaries), 34)
            for uid in (ROOT, OTHER):
                self.assertEqual(traces[uid]["summary"].get("links"),
                                 [{"from": uid, "root": CHILD, "target": CHILD}])

    def test_non_launch_commands_never_claim_a_receipt(self):
        for command in (SCRIPT + " profiles", SCRIPT + " ask --dry-run sample",
                        SCRIPT + " job 20260101-000000-000001 --wait 60",
                        "python C:/fixture/unrelated.py ask", "Write-Output '" + ASK + "'"):
            with self.subTest(command=command):
                source = caller((command, receipt()))
                _, traces = build([source, child()], {ROOT, CHILD})
                self.assertEqual(set(traces), {ROOT, CHILD})
                self.assertNotIn("cliCalls", traces[ROOT]["summary"])

    def test_detached_job_joins_once_by_job_id_across_turns(self):
        job = "20260101-000000-000001"
        launch = (SCRIPT + " ask --detach sample", json.dumps(dict(job_id=job, status="running")))
        poll = SCRIPT + f" job {job} --wait 180"
        source = caller(launch, (poll, receipt()), (poll, receipt()))
        summaries, traces = build([source, child()], {ROOT, CHILD})
        self.assertEqual(set(traces), {ROOT})
        self.assertEqual(summaries[0]["cliCalls"], {"codex": 1})
        self.assertNotIn(job, json.dumps(traces))
        for other in (receipt(2), receipt().replace(CHILD, OTHER)):
            unmatched = caller(launch, (poll, other))
            self.assertEqual(set(build([unmatched, child()], {ROOT, CHILD})[1]), {ROOT, CHILD})
        ambiguous = caller(launch, (poll, receipt()), (poll, receipt().replace(CHILD, OTHER)))
        self.assertEqual(set(build([ambiguous, child()], {ROOT, CHILD})[1]), {ROOT, CHILD})

    def test_only_real_flags_and_verified_ids_select_the_child(self):
        quoted = (r'& "C:\Program Files\python.exe" -X utf8 "C:\My Skills\cc_cowork.py" ask '
                  f'"example --resume {OTHER}"')
        source = caller((quoted, "Exit code: 0\nWall time: 75 seconds\nOutput:\n" + receipt()))
        self.assertEqual(set(build([source, child()], {ROOT, CHILD})[1]), {ROOT})
        for command, output in [(RESUME.replace(CHILD, OTHER), receipt()),
                                (ASK, receipt() + "\n" + receipt(2)),
                                (ASK, json.dumps({"session_id": CHILD})),
                                (SCRIPT + " ask --dry-run", receipt()),
                                ("echo ignore; " + ASK + "; echo fake", receipt())]:
            with self.subTest(command=command):
                source = caller((command, output))
                self.assertFalse(any(e.get("target") for t in source["turns"] for e in t["events"]))

    def test_nested_output_cannot_choose_a_child(self):
        for output in (json.dumps({"result": json.loads(receipt())}), "PRIVATE_ANSWER " + CHILD):
            source = caller((ASK, output))
            _, traces = build([source, child()], {ROOT, CHILD})
            self.assertEqual(set(traces), {ROOT, CHILD})
            self.assertNotIn("links", traces[ROOT]["summary"])
            self.assertNotIn("PRIVATE_", json.dumps(traces))


if __name__ == "__main__":
    unittest.main()
