"""End-to-end checks using synthetic, temporary CLI homes only."""
from base64 import b64encode
from http.client import HTTPConnection
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import UUID

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from sessionmap.store import Store  # noqa: E402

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
        with patch.object(Path, "home", return_value=base):
            self.store = Store(self.root, self.codex, self.claude)

    def environment(self):
        # No installed CLI, credentials, or real home directory in the child.
        base = self.root.parent
        env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "LANG") if k in os.environ}
        env.update({k: str(base) for k in ("HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "TEMP", "TMP")})
        return dict(env, PATH=str(self.root), CODEX_HOME=str(self.codex), CLAUDE_CONFIG_DIR=str(self.claude))

    def dashboard(self, *flags):
        self.codex.mkdir(exist_ok=True)
        self.claude.mkdir(exist_ok=True)
        log = self.root.parent / "monitor.log"
        with log.open("wb") as output:
            process = subprocess.Popen(
                [sys.executable, "-I", "-S", "-B", "-X", "utf8", str(REPO / "run_monitor.py"),
                 "--root", str(self.root), "--port", "0", "--no-open", *flags],
                cwd=self.root, env=self.environment(), stdin=subprocess.DEVNULL,
                stdout=output, stderr=subprocess.STDOUT)

        def stop():
            if process.poll() is None:
                process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)

        self.addCleanup(stop)
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline and process.poll() is None:
            match = re.search(rb"http://127\.0\.0\.1:(\d+)/", log.read_bytes())
            if match:
                self.port = int(match[1])
                return
            time.sleep(.03)
        self.fail(log.read_text(encoding="utf-8", errors="replace"))

    def request(self, path, payload=None, *, status=200, **headers):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            meta = {"Origin": f"http://127.0.0.1:{self.port}", "Sec-Fetch-Site": "same-origin",
                    "Content-Type": "application/json", "X-AutoAI-Chat": "1", **headers}
            body = None if payload is None else json.dumps(payload)
            conn.request("GET" if body is None else "POST", path, body, meta)
            response = conn.getresponse()
            raw = response.read()
            self.assertEqual(response.status, status, path)
            return json.loads(raw) if raw and path.startswith("/api/") else raw
        finally:
            conn.close()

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
            env=self.environment(),
            capture_output=True, encoding="utf-8")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertRegex(run.stdout, r"roots:\s*1\b.*unresolved:\s*1\b")
        self.assertNotIn(MARKER, run.stdout + run.stderr)

    def test_dashboard_default_no_chat_and_project_edits(self):
        self.caller(MARKER)
        self.dashboard()
        info = self.request("/api/sessions")
        self.assertIs(info["chatEnabled"], False)
        self.request("/api/chat", {"action": "info"}, status=404)
        self.assertTrue(self.request("/projects.js"))
        create = dict(action="projects", op="create", version=info["projects"]["version"],
                      name="Example project", sessions=[ROOT])
        self.request("/api/projects", create, Origin="https://other.invalid", status=403)
        created = self.request("/api/projects", create)
        self.assertEqual(self.request("/api/sessions")["projects"]["assigned"][ROOT], created["changedId"])
        self.assertEqual(list(self.root.iterdir()), [])

    def test_opt_in_chat_text_upload_and_drop(self):
        self.dashboard("--chat")
        self.assertIs(self.request("/api/sessions")["chatEnabled"], True)
        for asset in ("/chat.js", "/attachments.js", "/attachments.css"):
            self.assertTrue(self.request(asset), asset)
        endpoint = "/api/chat"
        self.request(endpoint, {"action": "info"}, Origin="https://other.invalid", status=403)
        info = self.request(endpoint, {"action": "info"})
        self.assertTrue(info["uploads"])
        self.assertEqual(info["providers"], [])
        text = ("Ghi chú\n" + MARKER).encode()
        start = dict(action="uploadStart", name="example.txt", size=len(text))
        key = self.request(endpoint, start)["id"]
        chunk = dict(action="uploadChunk", id=key, offset=0, data=b64encode(text).decode())
        self.request(endpoint, chunk, status=400)
        sent = self.request(endpoint, chunk, **{"X-AutoAI-Upload": "chunk"})
        self.assertEqual(sent, {"offset": len(text)})
        poll = dict(action="uploadStatus", id=key)
        deadline = time.monotonic() + 15
        while True:
            data = self.request(endpoint, poll)
            self.assertNotIn(MARKER, json.dumps(data))
            if data.get("state") == "ready":
                break
            self.assertEqual(data.get("state"), "preparing", data)
            self.assertLess(time.monotonic(), deadline)
            time.sleep(.03)
        self.assertEqual(self.request(endpoint, dict(action="uploadDrop", id=key)), {"ok": True})
        self.assertIn("error", self.request(endpoint, poll))
        self.assertNotIn(MARKER.encode(), (self.root.parent / "monitor.log").read_bytes())
        self.assertEqual(list(self.root.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
