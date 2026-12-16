"""End-to-end checks using synthetic, temporary CLI homes only."""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from uuid import UUID

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from sessionmap.store import Store

ROOT, CHILD, LEAF = (str(UUID(int=i)) for i in range(1, 4))
T = 1_700_000_000
MARKER = "fixture-private-text"


def write_rows(path, *rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


def event(kind, offset, **payload):
    return dict(type=kind, timestamp=T + offset, payload=payload)


class MonitorTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.root, self.outside = base / "work", base / "work-other"
        self.codex, self.claude = base / "codex", base / "claude"
        self.root.mkdir()
        self.store = Store(self.root, self.codex, self.claude)

    def caller(self, output):
        cmd = f"$payload = '{MARKER}'; $payload | claude -p --output-format json"
        write_rows(self.codex / "sessions" / f"{ROOT}.jsonl",
                   event("session_meta", 0, id=ROOT, cwd=str(self.root)),
                   event("event_msg", 0, type="task_started"),
                   event("response_item", 1, type="function_call", name="exec_command",
                         call_id="call", arguments=json.dumps({"cmd": cmd})),
                   event("response_item", 8, type="function_call_output", call_id="call", output=output),
                   event("token_usage_record", 9, response_id="r", usage={"input_tokens": 10}),
                   event("event_msg", 10, type="task_complete", duration_ms=10000))

    def outside_chain(self):
        # The sibling directory shares the workspace prefix. Only explicit links may include it.
        slug = re.sub("[^a-zA-Z0-9]", "-", str(self.outside))
        tool = dict(type="tool_use", id="tool", name="Bash", input={"command": f"codex exec {MARKER}"})
        result = dict(type="tool_result", tool_use_id="tool", content=f"{MARKER}\nsession id: {LEAF}")
        write_rows(self.claude / "projects" / slug / f"{CHILD}.jsonl",
                   dict(type="user", timestamp=T+2, cwd=str(self.outside), message={"content": MARKER}),
                   dict(type="assistant", timestamp=T+3, message={"content": [tool], "usage": {"output_tokens": 2}}),
                   dict(type="user", timestamp=T+7, message={"content": [result]}))
        write_rows(self.codex / "sessions" / f"{LEAF}.jsonl",
                   event("session_meta", 4, id=LEAF, cwd=str(self.outside)),
                   event("event_msg", 4, type="task_started"),
                   event("token_usage_record", 5, response_id="r", usage={"output_tokens": 3}),
                   event("event_msg", 6, type="task_complete", duration_ms=2000))

    def test_bidirectional_chain_title_and_privacy(self):
        self.outside_chain()
        self.assertEqual(self.store.overview()["sessions"], [])
        self.caller(json.dumps({"type": "result", "session_id": CHILD, "result": MARKER}))
        write_rows(self.codex / "session_index.jsonl", {"id": ROOT, "thread_name": "Sample workflow"})
        summary, = self.store.overview()["sessions"]
        self.assertEqual(summary["title"], "Sample workflow")
        self.assertEqual(summary["cliCalls"], {"codex": 1, "claude": 1})
        self.assertEqual((summary["total"], summary["ms"], summary["unresolved"]), (15, 10000, 0))
        nodes = self.store.traces[ROOT]["nodes"]
        self.assertEqual({n["id"]: n["parent"] for n in nodes}, {ROOT: None, CHILD: ROOT, LEAF: CHILD})
        self.assertNotIn(MARKER, json.dumps(self.store.traces))

    def test_unstructured_output_does_not_import_unrelated_sessions(self):
        self.outside_chain()
        self.caller(f"{MARKER} mentions {CHILD}")
        summary, = self.store.overview()["sessions"]
        self.assertEqual((summary["count"], summary["unresolved"], summary["total"]), (1, 1, 10))
        self.assertTrue(summary["partial"])
        self.assertNotIn(CHILD, json.dumps(self.store.traces))

    def test_isolated_check_from_another_directory(self):
        self.caller(MARKER)
        self.claude.mkdir()
        run = subprocess.run(
            [sys.executable, "-I", "-S", "-B", "-X", "utf8", str(REPO / "run_monitor.py"),
             "--root", str(self.root), "--check"], cwd=self.root, timeout=15,
            env=dict(os.environ, CODEX_HOME=str(self.codex), CLAUDE_CONFIG_DIR=str(self.claude)),
            capture_output=True, encoding="utf-8")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertRegex(run.stdout, r"roots:\s*1\b.*unresolved:\s*1\b")
        self.assertNotIn(MARKER, run.stdout + run.stderr)


if __name__ == "__main__":
    unittest.main()
