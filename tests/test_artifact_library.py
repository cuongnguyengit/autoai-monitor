"""Only temporary project files and a stand-in for the Open Artifacts launcher."""
import hashlib
import json
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sessionmap import artifact_library as library  # noqa: E402

ID = "art_0012345678abcdef"
URL = library.PREFIX + ID
TEXT = "<!doctype html><p>Trang đầu</p>"
SHA = hashlib.sha256(TEXT.encode()).hexdigest()
ADDRESS = "http://127.0.0.1:42189/"


class LibraryTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "project with spaces"
        self.folder = self.root / "outputs/agent-artifacts/report"
        self.folder.mkdir(parents=True)
        self.index = self.folder / "index.html"
        self.index.write_bytes(TEXT.encode())
        self.item = dict(url=URL, type="page", title="Báo cáo", root=str(self.folder),
                         owner="private", view_url="https://invalid.example/")
        self.calls = []
        self.enterContext(patch.object(library, "_cache", {}))
        self.enterContext(patch.object(library, "installed", return_value=True))
        self.enterContext(patch.object(library, "port_for", return_value=42189))
        self.enterContext(patch.object(library, "command", side_effect=lambda root: [
            "fake-node", "fake-launcher", str(root), "mcp", "--harness", "codex"]))
        self.process = self.enterContext(patch.object(library.subprocess, "run", side_effect=self.launch))

    def launch(self, argv, **kw):
        self.assertEqual(argv, ["fake-node", "fake-launcher", str(kw["cwd"]), "monitor-stdin"])
        self.assertFalse(kw["shell"])
        self.assertEqual(kw["stderr"], subprocess.DEVNULL)
        self.assertLessEqual(kw["timeout"], 30)
        query = json.loads(kw["input"])
        self.calls.append(query)
        data = self.respond(query)
        return subprocess.CompletedProcess(argv, int("error" in data), json.dumps(data).encode())

    def respond(self, query):
        if query["action"] == "list":
            return {"artifacts": [self.item]}
        self.assertEqual(query["url"], URL)
        if query["action"] == "publish":
            self.assertEqual(query["if_match"], {"index.html": SHA})
            self.assertEqual(set(query["files"]), {"index.html"})
            raw = query["files"]["index.html"].encode()
            self.index.write_bytes(raw)
            return {"written": [{"path": "index.html", "sha256": hashlib.sha256(raw).hexdigest()}]}
        self.assertEqual((query["action"], query["name"]), ("call", "read"))
        if not query["args"]:
            return {"files": [{"id": "a", "name": "Chính", "rev": "r1", "internal": "private"},
                              {"id": "b", "name": "Phụ", "rev": "r2"}]}
        self.assertEqual(query["args"], {"call": {"ref": {"object": "node", "id": "b"},
                                                   "payload": {"kind": "markdown"}}})
        return {"markdown": "# Nội dung", "rev": "r2", "internal": "private"}

    def request(self, action="artifactRead", **kw):
        return library.dispatch(self.root, {"action": action, "id": ID, **kw})

    def test_daemon_default_folder(self):
        target = self.root / "artifacts" / "report"
        target.mkdir(parents=True)
        (target / "index.html").write_bytes(TEXT.encode())
        self.item["root"] = str(target)
        self.assertEqual(self.request()["content"], TEXT)

    def test_list_and_page_roundtrip(self):
        meta = dict(id=ID, title="Báo cáo", type="page", updated="", url=ADDRESS + "a/" + ID)
        self.assertEqual(self.request("artifacts"), {"items": [meta], "baseUrl": ADDRESS})
        self.assertEqual(self.request(), {"item": meta, "content": TEXT, "revision": SHA})
        self.assertTrue(self.request(revision=SHA)["unchanged"])
        self.assertEqual(self.request("artifactSave", revision=SHA, content=TEXT), {"revision": SHA})
        fresh = TEXT + "!" * 185_000
        result = self.request("artifactSave", revision=SHA, content=fresh, path="other", url="other")
        self.assertEqual(result, {"revision": hashlib.sha256(fresh.encode()).hexdigest()})
        self.assertEqual(self.request(revision=SHA)["content"], fresh)
        self.assertTrue(self.request("artifactSave", revision=SHA, content=TEXT)["conflict"])
        self.assertEqual(sum(q["action"] == "publish" for q in self.calls), 1)

    def test_docs_are_read_only_and_only_listed_tabs_are_passed_to_the_engine(self):
        self.item["type"] = "docs"
        self.assertTrue(self.request(revision="r1")["unchanged"])
        doc = self.request(tab="b", name="replace", args={"write": True})
        self.assertEqual(doc["tabs"], [{"id": "a", "name": "Chính"}, {"id": "b", "name": "Phụ"}])
        self.assertEqual((doc["markdown"], doc["tab"], doc["revision"]), ("# Nội dung", "b", "r2"))
        self.assertNotIn("private", repr(doc))
        self.assertIn("error", self.request(tab="../../other"))
        self.assertIn("error", self.request("artifactSave", revision="r2", content="new"))
        self.assertFalse(any(q["action"] == "publish" for q in self.calls))

    def test_rejects_unknown_id_action_and_invalid_content(self):
        self.assertIn("error", self.request("publish"))
        for ident in (None, "", "../outside", ID + "/x", ["x"], "art_00000000"):
            self.assertIn("error", self.request(id=ident, path=str(self.index)))
        for bad in ("", "  ", "\0x", 1, {}, "đ" * (library.MAX_PAGE // 2 + 1)):
            self.assertIn("error", self.request("artifactSave", revision=SHA, content=bad))
        self.assertIn("error", self.request("artifactSave", revision="*", content="!"))
        self.assertTrue(all(q["action"] == "list" for q in self.calls))

    def test_membership_is_project_local_even_when_cached(self):
        self.assertEqual(self.request()["content"], TEXT)
        other = self.root.parent / "another"
        other.mkdir()
        self.assertIn("error", library.dispatch(other, {"action": "artifactRead", "id": ID}))
        self.item["root"] = str(other)
        self.assertEqual(self.request("artifacts")["items"], [])
        self.assertIn("error", self.request("artifactSave", revision=SHA, content="overwrite"))
        self.assertEqual(self.index.read_bytes(), TEXT.encode())

    def test_hardlinks_and_overlong_pages_are_rejected(self):
        linked = self.root / "second.html"
        linked.hardlink_to(self.index)
        self.assertIn("error", self.request())
        self.assertIn("error", self.request("artifactSave", revision=SHA, content="new"))
        self.assertEqual(linked.read_bytes(), TEXT.encode())
        linked.unlink()
        self.index.write_bytes(b"!" * (library.MAX_PAGE + 1))
        self.assertIn("error", self.request())

    def test_redirected_ancestor_is_rejected_even_after_lookup(self):
        self.assertIn("content", self.request())
        outputs = self.root / "outputs"
        original = Path.lstat

        def redirected(path):
            if path == outputs:
                # A Windows junction may still report itself as a directory.
                return SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
            return original(path)

        with patch.object(Path, "lstat", redirected):
            self.assertIn("error", self.request())
            self.assertEqual(self.request("artifacts")["items"], [])

    def test_list_follows_cursor_and_ignores_malformed_or_external_entries(self):
        def respond(query):
            if "cursor" in query:
                self.assertEqual(query["cursor"], "200")
                return {"artifacts": [self.item]}
            return {"artifacts": [None, {"url": URL}, dict(self.item, url="file:///" + ID),
                                  dict(self.item, root=str(self.folder.parent))], "next_cursor": "200"}
        self.respond = respond
        self.assertEqual([r["id"] for r in self.request("artifacts")["items"]], [ID])
        self.assertEqual(len(self.calls), 2)

    def test_daemon_conflict_is_not_retried_and_writes_need_a_confirmed_digest(self):
        for response, conflict in (({"error": {"code": "conflict", "message": "private"}}, True),
                                   ({"written": [{"path": "index.html", "sha256": SHA}]}, False)):
            self.calls.clear()
            self.respond = lambda q: {"artifacts": [self.item]} if q["action"] == "list" else response
            result = self.request("artifactSave", revision=SHA, content="private")
            self.assertEqual(result.get("conflict"), conflict)
            self.assertNotIn("private", repr(result))
            self.assertEqual([q["action"] for q in self.calls], ["list", "publish"])

    def test_unavailable_does_not_launch_or_leak_errors(self):
        with patch.object(library, "installed", return_value=False):
            self.assertIn("error", self.request("artifacts"))
            self.process.assert_not_called()
        self.process.side_effect = subprocess.TimeoutExpired(["private"], 10)
        self.assertEqual(self.request("artifacts"), {"error": library.UNAVAILABLE})
