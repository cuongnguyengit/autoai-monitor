"""Exercise the actual local Chat gate with an isolated home and RFC 6238 data."""
import os
from pathlib import Path
import stat
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sessionmap import chat, full_access as otp
from sessionmap.store import Store


@unittest.skipUnless(sys.platform in ("linux", "win32"), "OTP platform")
class ChatOtpTest(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = base / "workspace"
        self.root.mkdir()
        self.enterContext(patch.dict(os.environ, {
            "XDG_STATE_HOME": str(base / "state"), "LOCALAPPDATA": str(base / "appdata")}))
        self.enterContext(patch.object(chat, "executables", return_value={"claude": "fake", "codex": "fake"}))
        self.now = 59
        self.enterContext(patch.object(otp, "time", SimpleNamespace(
            time=lambda: self.now, monotonic=lambda: self.now)))
        self.hub = chat.Chat(Store(self.root, base / "codex", base / "claude"))
        self.addCleanup(self.hub.close)
        self.gate = self.hub.gate
        self.assertEqual(self.hub.dispatch({"action": "otpStatus"}),
                         {"available": True, "configured": False})
        self.gate.enroll(b"12345678901234567890", "287082")
        self.now = 61
        self.assertEqual(self.hub.dispatch({"action": "otpStatus"}),
                         {"available": True, "configured": True})
        self.request = dict(action="unlockFull", provider="claude", id=None, otp="359152",
                            unlockHours=0, _unlockOrigin="http://127.0.0.1:8765")

    def issue(self, hours):
        result = self.hub.dispatch(dict(self.request, unlockHours=hours))
        self.assertNotIn("error", result)
        self.assertIs(result["unlockOnce"], hours == 0)
        self.assertEqual(result["unlockSeconds"], hours * 3600 or 300)
        self.assertFalse(self.hub.jobs)
        return dict(useUnlock=True, _unlockOrigin=self.request["_unlockOrigin"],
                    _unlockCookie=result["_unlockCookie"])

    def test_single_turn_is_bound_to_provider_and_consumed_once(self):
        self.assertIn("error", self.hub.dispatch(dict(self.request, otp="287082")))
        auth = self.issue(0)
        self.assertIn("error", self.hub.dispatch(self.request))
        with self.assertRaises(otp.OtpError):
            self.hub.unlocks.authorize(self.gate, auth, "codex", self.root, None)
        grant, _ = self.hub.unlocks.authorize(self.gate, auth, "claude", self.root, None)
        otp.require_grant(grant, "claude", self.root, None)
        with self.assertRaises(otp.OtpError):
            self.hub.unlocks.authorize(self.gate, auth, "claude", self.root, None)

    def test_expiry(self):
        auth = self.issue(4)
        for provider in ("claude", "codex"):
            grant, _ = self.hub.unlocks.authorize(self.gate, auth, provider, self.root, None)
            otp.require_grant(grant, provider, self.root, None)
        self.now += 4 * 3600
        with self.assertRaises(otp.OtpError):
            self.hub.unlocks.authorize(self.gate, auth, "claude", self.root, None)

    def test_no_unsupported_duration_or_payload(self):
        for invalid in (dict(unlockHours=3), dict(unlockHours=False), dict(text="unsent")):
            self.assertIn("error", self.hub.dispatch(dict(self.request, **invalid)))
        self.issue(6)

    def test_revoke(self):
        auth = self.issue(8)
        self.hub.dispatch(dict(auth, action="revokeUnlock"))
        with self.assertRaises(otp.OtpError):
            self.hub.unlocks.authorize(self.gate, auth, "claude", self.root, None)

    @unittest.skipUnless(sys.platform == "linux", "Unix filesystem")
    def test_linux_permissions_and_workspace_isolation(self):
        path = self.gate.path
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o700)
        other = otp.OtpGate(self.root.parent / "other")
        other.path.write_bytes(path.read_bytes())
        other.path.chmod(0o600)
        self.assertFalse(other.configured())
        path.chmod(0o640)
        self.assertFalse(self.gate.configured())
        self.assertIn("error", self.hub.dispatch(self.request))
