"""Test display-only paging, including the sparse index used for large files."""
import json
from collections import deque
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sessionmap import conversation as c


def line(text, role="user"):
    return json.dumps({"type": role, "message": {"role": role, "content": text}},
                      ensure_ascii=False, separators=(",", ":")).encode() + b"\n"


class IndexTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / "session.jsonl"
        self.enterContext(patch.object(c, "_INDEX_MIN", 0))
        self.enterContext(patch.object(c, "_INDEX", deque(maxlen=12)))

    def test_valid_records_unchanged_and_no_text_in_index(self):
        tool = line([{"tool_use_id": "abc", "type": "tool_result", "content": "discard"}])
        metadata = b'{"type":"api-request","message":"discard"}\n'
        self.assertTrue(c._claude_skip(tool))
        self.assertTrue(c._claude_skip(metadata))
        nested = {"metadata": {"type": "tool_result"}, "type": "assistant",
                  "message": {"role": "assistant", "content": [
                      {"type": "thinking", "thinking": "discard"},
                      {"type": "text", "text": "giữ lại"}]}}
        embedded = '"type":"tool_use"'
        unusual = json.dumps(nested).encode() + b"\n"
        self.path.write_bytes(line("fixture-private") + metadata + tool + unusual + line(embedded))
        expected = ["fixture-private", "giữ lại", embedded]
        for _ in range(2):
            page = c.history("claude", [self.path])
            self.assertEqual([m["text"] for m in page["messages"]], expected)
        self.assertNotIn("fixture-private", repr(c._INDEX))
        self.assertTrue(all(type(i) is int for i in c._INDEX[0][1]))

    def test_pages_across_files_read_only_selected_lines_and_invalidate(self):
        second = self.root / "other.jsonl"
        self.path.write_bytes(b"".join(line("m" + str(i)) for i in range(8)))
        second.write_bytes(line("m8") + line("m9"))
        def page(before=None):
            result = c.history("claude", [self.path, second], limit=3, before=before)
            return [m["text"] for m in result["messages"]], result["before"]
        self.assertEqual(page(), (["m7", "m8", "m9"], 7))
        with patch.object(c, "_claude_message", wraps=c._claude_message) as decode:
            self.assertEqual(page(7), (["m4", "m5", "m6"], 4))
            self.assertEqual(decode.call_count, 3)
        with second.open("ab") as f:
            f.write(line("m10"))
        self.assertEqual(page(), (["m8", "m9", "m10"], 8))
        second.write_bytes(line("after-truncate"))
        self.assertEqual(page(), (["m6", "m7", "after-truncate"], 6))
        self.assertEqual(page(0), ([], None))

    def test_short_read_and_oversized_index_do_not_cache_an_incomplete_page(self):
        self.path.write_bytes(line("first") + line("second") + line("third"))
        self.assertEqual(len(c.history("claude", [self.path], before=1)["messages"]), 1)
        self.assertFalse(c._INDEX)
        with patch.object(c, "_INDEX_MAX", 2):
            self.assertEqual(len(c.history("claude", [self.path])["messages"]), 3)
        self.assertFalse(c._INDEX)
