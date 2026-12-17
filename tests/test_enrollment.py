"""OTP entry points with a fake desktop, gate and child. Never touch a real key."""
from contextlib import redirect_stdout
import io
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from sessionmap import enrollment, otp_setup  # noqa: E402


class EnrollmentTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(enrollment, "_WINDOWS", True))
        self.gate = self.enterContext(patch.object(otp_setup, "OtpGate")).return_value
        self.gate.configured.return_value = False
        self.spawn = self.enterContext(patch.object(subprocess, "Popen"))
        self.launch = enrollment.setup_launcher(self.root, self.gate)

    def child(self, status, exit_code=None):
        process = Mock(stdout=io.BytesIO(status))
        process.poll.return_value = exit_code
        self.spawn.return_value = process
        return process

    def test_setup_flag_opens_only_the_selected_project(self):
        argv = [str(REPO / "run_monitor.py"), "--setup-otp", "--root", str(self.root)]
        with patch.object(sys, "argv", argv), patch.object(sys, "path", sys.path.copy()), \
                patch.object(enrollment, "setup_otp") as setup, redirect_stdout(io.StringIO()):
            runpy.run_path(argv[0], run_name="__main__")
        setup.assert_called_once_with(self.root)
        self.spawn.assert_not_called()

    def test_fake_window_reports_ready_only_after_becoming_visible(self):
        tk = Mock()
        window = tk.Tk.return_value
        window.winfo_fpixels.return_value = 96
        window.winfo_screenwidth.return_value = window.winfo_screenheight.return_value = 1000
        window.winfo_reqwidth.return_value = window.winfo_reqheight.return_value = 400
        window.after_idle.side_effect = lambda fn: fn()
        output = io.StringIO()
        with patch.dict(sys.modules, tkinter=tk), redirect_stdout(output):
            enrollment._child(self.root)
        calls = [call[0] for call in window.method_calls]
        self.assertLess(calls.index("deiconify"), calls.index("after_idle"))
        self.assertEqual(output.getvalue(), "ready\n")
        self.gate.enroll.assert_not_called()
        tk.Canvas.assert_not_called()

    def test_unsupported_platform_and_missing_tk(self):
        with patch.object(enrollment, "_WINDOWS", False):
            with self.assertRaisesRegex(RuntimeError, "Windows"):
                enrollment.setup_otp(self.root)
            self.assertIn("Windows", self.launch()["error"])
            self.gate.configured.assert_not_called()
        with patch.dict(sys.modules, tkinter=None):
            with self.assertRaisesRegex(RuntimeError, "Tkinter"):
                enrollment.setup_otp(self.root)
        self.spawn.assert_not_called()

    def test_child_never_echoes_exceptions(self):
        with patch.object(otp_setup, "enroll", side_effect=ValueError("private diagnostic")):
            output = io.StringIO()
            with redirect_stdout(output):
                enrollment._child(self.root)
            self.assertEqual(output.getvalue(), "failed\n")

    def test_zipapp_uses_one_isolated_child_and_respects_existing_enrollment(self):
        bundle = self.root / "test app.pyz"
        bundle.touch()
        child = self.child(b"ready\r\n")
        with patch.object(enrollment, "__file__", str(bundle / "sessionmap/enrollment.py")):
            self.assertEqual(self.launch(), {"opened": True})
            self.assertEqual(self.launch(), {"opened": True})
        self.spawn.assert_called_once()
        cmd, = self.spawn.call_args.args
        options = self.spawn.call_args.kwargs
        self.assertEqual(cmd[1:4], ["-I", "-S", "-B"])
        self.assertEqual(cmd[-2:], [str(bundle), str(self.root)])
        self.assertEqual(options["cwd"], bundle.parent)
        self.assertEqual(options["stderr"], subprocess.DEVNULL)
        self.assertEqual(options["stdin"], subprocess.DEVNULL)
        self.assertTrue(child.stdout.closed)
        self.gate.configured.return_value = True
        self.assertEqual(self.launch(), {"configured": True})
        self.spawn.assert_called_once()

    def test_failed_or_missing_window_does_not_claim_success_and_can_retry(self):
        for raw, expected in ((b"tk\n", "Tkinter"), (b"display\n", "giao diện"),
                              (b"private", "--setup-otp"), (b"", "--setup-otp"), (b"ready\n", "--setup-otp")):
            self.child(raw, exit_code=1)
            result = self.launch()
            self.assertIn(expected, result["error"])
            self.assertNotIn("private", result["error"])
        self.spawn.side_effect = OSError("private path")
        self.assertNotIn("private", self.launch()["error"])
        self.spawn.side_effect = None
        self.child(b"ready\n")
        self.assertEqual(self.launch(), {"opened": True})

    def test_hung_start_is_bounded(self):
        process = self.child(b"")
        with patch.object(enrollment.queue.Queue, "get", side_effect=enrollment.queue.Empty):
            self.assertIn("error", self.launch())
        process.kill.assert_called_once()
        process.wait.assert_called_once_with(timeout=2)


if __name__ == "__main__":
    unittest.main()
