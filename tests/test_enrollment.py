"""OTP entry points with a fake desktop, gate and child. Never touch a real key."""
from contextlib import redirect_stdout
import base64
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
        self.enterContext(patch.object(enrollment.full_access, "otp_supported", return_value=True))
        self.enterContext(patch.object(enrollment, "_LINUX", False))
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
        with patch.object(enrollment.full_access, "otp_supported", return_value=False):
            with self.assertRaisesRegex(RuntimeError, "Windows"):
                enrollment.setup_otp(self.root)
            self.assertIn("Windows", self.launch()["error"])
            self.gate.configured.assert_not_called()
        with patch.dict(sys.modules, tkinter=None):
            with self.assertRaisesRegex(RuntimeError, "Tkinter"):
                enrollment.setup_otp(self.root)
        self.spawn.assert_not_called()

    def test_linux_uses_tk_first_and_never_shows_a_terminal_qr_from_the_web(self):
        with patch.object(enrollment, "_LINUX", True), patch.object(otp_setup, "enroll") as tk, \
                patch.object(otp_setup, "enroll_terminal") as terminal:
            enrollment.setup_otp(self.root)
            tk.assert_called_once_with(self.root, ready=None)
            terminal.assert_not_called()
            for word, reason in (("display", otp_setup.NO_DISPLAY), ("tk", otp_setup.NO_TK)):
                tk.side_effect = otp_setup.OtpError(reason)
                out = io.StringIO()
                with redirect_stdout(out):
                    enrollment._child(self.root)
                self.assertEqual(out.getvalue(), word + "\n")
                self.child(out.getvalue().encode(), exit_code=1)
                self.assertIn("autoai-monitor --setup-otp", self.launch()["error"])
                terminal.assert_not_called()
                enrollment.setup_otp(self.root)
                terminal.assert_called_once_with(self.root)
                terminal.reset_mock()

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


class TerminalEnrollmentTest(unittest.TestCase):
    def setUp(self):
        self.root = Path("dự án " * 16)
        self.secret = b"x" * 20
        self.gate = self.enterContext(patch.object(otp_setup, "OtpGate")).return_value
        self.gate.configured.return_value = False
        self.random = self.enterContext(patch.object(otp_setup, "secrets"))
        self.random.token_bytes.return_value = self.secret
        self.out = io.StringIO()
        self.out.isatty = lambda: True
        self.out.fileno = lambda: 42
        for stream in ("stdin", "stdout", "stderr"):
            self.enterContext(patch.object(sys, stream, self.out))
        self.os = self.enterContext(patch.object(otp_setup, "os"))
        self.os.ttyname.return_value = "/dev/pts/fixture"
        self.os.get_terminal_size.return_value = (80, 24)
        self.term = Mock(ICANON=2, ECHO=8, ECHONL=64, TCSAFLUSH=2)
        self.term.tcgetattr.return_value = [0, 0, 0, 74]
        self.enterContext(patch.dict(sys.modules, termios=self.term))
        self.wait = self.enterContext(patch.object(otp_setup, "select")).select
        self.wait.return_value = ([42], [], [])
        self.clock = self.enterContext(patch.object(otp_setup, "time")).monotonic
        self.clock.return_value = 10
        self.match = self.enterContext(patch.object(otp_setup, "_match", return_value=1))

    def assert_restored(self):
        first, last = self.term.tcsetattr.call_args_list
        self.assertEqual(first.args[2][3], self.term.ICANON)
        self.assertEqual(last.args[2], [0, 0, 0, 74])
        output = self.out.getvalue()
        self.assertIn("\033[?1049h", output)
        self.assertIn("\033[2J\033[H\033[?1049l", output)
        self.assertNotIn("otpauth:", output)
        self.assertNotIn(base64.b32encode(self.secret).decode(), output)
        self.assertNotIn("123456", output)

    def test_terminal_validates_six_digits_and_shares_one_deadline_across_retries(self):
        self.os.read.side_effect = [b"1234567\n", b"abc123\n", b"999999\n", b"123456\n"]
        self.match.side_effect = [-1, 1]
        self.clock.side_effect = range(10, 20)
        otp_setup.enroll_terminal(self.root)
        self.gate.enroll.assert_called_once_with(self.secret, "123456")
        self.assertEqual([call.args[-1] for call in self.wait.call_args_list], [299, 297, 295, 293])
        self.assertIn("Mã chưa đúng", self.out.getvalue())
        self.assertEqual(self.out.getvalue().count("\033[30;107m"), 23)
        self.assert_restored()

    def test_no_qr_on_redirection_or_mismatched_ttys_or_existing_key(self):
        for stream in ("stdin", "stdout", "stderr"):
            with patch.object(sys, stream, io.StringIO()), self.assertRaisesRegex(RuntimeError, "terminal"):
                otp_setup.enroll_terminal(self.root)
        self.os.ttyname.side_effect = ["tty0", "tty1", "tty0"]
        with self.assertRaisesRegex(RuntimeError, "terminal"):
            otp_setup.enroll_terminal(self.root)
        self.os.ttyname.side_effect = None
        self.gate.configured.return_value = True
        otp_setup.enroll_terminal(self.root)
        self.random.token_bytes.assert_not_called()
        self.term.tcsetattr.assert_not_called()
        self.gate.enroll.assert_not_called()

    def test_timeout_restores_terminal_before_returning(self):
        self.wait.return_value = ([], [], [])
        with self.assertRaisesRegex(RuntimeError, "5 phút"):
            otp_setup.enroll_terminal(self.root)
        self.wait.assert_called_once_with([42], [], [], 300)
        self.os.read.assert_not_called()
        self.gate.enroll.assert_not_called()
        self.assert_restored()

    def test_cancel_or_late_input_cannot_commit(self):
        self.os.read.side_effect = KeyboardInterrupt
        with self.assertRaisesRegex(RuntimeError, "hủy"):
            otp_setup.enroll_terminal(self.root)
        self.assert_restored()
        self.os.read.side_effect = None
        self.os.read.return_value = b"123456\n"
        self.clock.side_effect = [10, 11, 310]
        with self.assertRaisesRegex(RuntimeError, "5 phút"):
            otp_setup.enroll_terminal(self.root)
        self.gate.enroll.assert_not_called()

    def test_concurrent_enrollment_is_not_overwritten(self):
        self.os.read.return_value = b"123456\n"
        self.gate.configured.side_effect = [False, True]
        otp_setup.enroll_terminal(self.root)
        self.gate.enroll.assert_not_called()
        self.assert_restored()

    def test_storage_failure_stops_without_echoing_diagnostic(self):
        self.os.read.return_value = b"123456\n"
        self.gate.enroll.side_effect = otp_setup.OtpError("private diagnostic")
        with self.assertRaises(otp_setup.OtpError) as failure:
            otp_setup.enroll_terminal(self.root)
        self.assertEqual(str(failure.exception), otp_setup.SAVE_FAILED)
        self.assertNotIn("private diagnostic", self.out.getvalue())
        self.os.read.assert_called_once()
        self.assert_restored()


if __name__ == "__main__":
    unittest.main()
