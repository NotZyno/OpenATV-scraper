"""CLI: argumenty, brak GUI, bledy, hasla i zapis na lokalnym modelu dekodera."""

import os
import runpy
import subprocess
import sys
import unittest
from contextlib import nullcontext, redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from browser_smoke import Decoder

import cli
from application import Application

PROJECT = Path(__file__).resolve().parents[1]
TOKEN = (
    "[reader]\nprotocol=cccam\ndevice=example.test,12000\nuser=test\npassword=test\n"
)


class CliTests(unittest.TestCase):
    def setUp(self) -> None:
        application = patch("cli.Application")
        self.factory = application.start()
        self.addCleanup(application.stop)
        self.app = self.factory.return_value
        self.app.validate_token.side_effect = Application.validate_token
        environment = patch.dict(os.environ, {}, clear=True)
        environment.start()
        self.addCleanup(environment.stop)
        self.stdout = StringIO()
        self.stderr = StringIO()

    def execute(self, args: list[str]) -> int:
        with redirect_stdout(self.stdout), redirect_stderr(self.stderr):
            return cli.main(args)

    def test_run_uses_ip_and_password_arguments_without_gui(self) -> None:
        self.assertEqual(
            self.execute(
                ["run", "--ip", "192.0.2.1", "--password", "argument-password"]
            ),
            0,
        )
        self.factory.assert_called_once_with(gui=False)
        self.app.run_selenium.assert_called_once_with(
            "192.0.2.1", "argument-password", headless=False
        )
        self.app.close.assert_called_once_with()

    def test_headless_flag_is_passed_to_browser_workflow(self) -> None:
        self.assertEqual(
            self.execute(
                ["run", "--ip", "192.0.2.1", "--password", "test", "--headless"]
            ),
            0,
        )
        self.app.run_selenium.assert_called_once_with(
            "192.0.2.1", "test", headless=True
        )

    def test_password_argument_is_required_for_every_decoder_command(self) -> None:
        with patch.dict(os.environ, {"OPENATV_PASSWORD": "env-password"}):
            for command in ("run", "check-token", "write-token"):
                args = [command, "--ip", "192.0.2.1"]
                if command == "write-token":
                    args.extend(["--file", "oscam.server"])

                with self.subTest(command=command):
                    with self.assertRaises(SystemExit) as error:
                        self.execute(args)
                    self.assertEqual(error.exception.code, 2)

        self.factory.assert_not_called()

    def test_explicit_password_overrides_environment(self) -> None:
        with patch.dict(os.environ, {"OPENATV_PASSWORD": "env-password"}):
            self.assertEqual(
                self.execute(
                    [
                        "check-token",
                        "--ip",
                        "192.0.2.1",
                        "--password",
                        "argument-password",
                    ]
                ),
                0,
            )
        self.app.check_token.assert_called_once_with("192.0.2.1", "argument-password")

    def test_update_needs_no_credentials(self) -> None:
        self.assertEqual(self.execute(["update"]), 0)
        self.app.download_update.assert_called_once_with()
        self.app.close.assert_called_once_with()

    def test_missing_ip_is_rejected_before_application_creation(self) -> None:
        with self.assertRaises(SystemExit) as error:
            self.execute(["check-token", "--password", "test"])
        self.assertEqual(error.exception.code, 2)
        self.factory.assert_not_called()

    def test_help_does_not_create_application(self) -> None:
        with self.assertRaises(SystemExit) as error:
            self.execute(["--help"])
        self.assertEqual(error.exception.code, 0)
        self.assertIn("write-token", self.stdout.getvalue())
        self.factory.assert_not_called()

    def test_invalid_token_file_does_not_connect(self) -> None:
        with TemporaryDirectory() as folder:
            path = Path(folder) / "invalid.server"
            path.write_text("not a token", encoding="utf-8")
            self.assertEqual(
                self.execute(
                    [
                        "write-token",
                        "--ip",
                        "192.0.2.1",
                        "--password",
                        "test",
                        "--file",
                        str(path),
                    ]
                ),
                1,
            )
        self.app.setup_ssh.assert_not_called()
        self.app.close.assert_called_once_with()
        self.assertIn("[reader]", self.stderr.getvalue())

    def test_missing_token_file_does_not_connect(self) -> None:
        with TemporaryDirectory() as folder:
            path = Path(folder) / "missing.server"
            self.assertEqual(
                self.execute(
                    [
                        "write-token",
                        "--ip",
                        "192.0.2.1",
                        "--password",
                        "test",
                        "--file",
                        str(path),
                    ]
                ),
                1,
            )
        self.app.setup_ssh.assert_not_called()
        self.app.close.assert_called_once_with()

    def test_operation_error_returns_nonzero_status_and_closes_resources(self) -> None:
        self.app.check_token.side_effect = RuntimeError("SSH unavailable")
        self.assertEqual(
            self.execute(["check-token", "--ip", "192.0.2.1", "--password", "test"]), 1
        )
        self.assertIn("SSH unavailable", self.stderr.getvalue())
        self.app.close.assert_called_once_with()

    def test_interrupt_propagates_to_main_after_cleanup(self) -> None:
        self.app.run_selenium.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.execute(["run", "--ip", "192.0.2.1", "--password", "test"])
        self.app.close.assert_called_once_with()


class CliIntegrationTests(unittest.TestCase):
    def test_write_bom_file_and_read_back_with_real_application_without_gui(
        self,
    ) -> None:
        with TemporaryDirectory() as folder:
            root = Path(folder)
            decoder = Decoder(root / "decoder")
            path = root / "oscam.server"
            path.write_text(TOKEN, encoding="utf-8-sig")
            app = Application(gui=False)
            self.assertIsNone(app.window)
            app.ssh_client = lambda ip, password: nullcontext(decoder)
            with (
                patch("cli.Application", return_value=app),
                redirect_stdout(StringIO()),
            ):
                status = cli.main(
                    [
                        "write-token",
                        "--ip",
                        "192.0.2.1",
                        "--password",
                        "test",
                        "--file",
                        str(path),
                    ]
                )
            self.assertEqual(status, 0)
            self.assertTrue(app.closing)
            self.assertEqual(decoder.path(decoder.CONFIG).read_bytes(), TOKEN.encode())
            self.assertEqual(
                decoder.path(decoder.CONFIG + ".bak").read_bytes(),
                b"previous configuration\n",
            )
            self.assertEqual(decoder.restarts, 1)

            app = Application(gui=False)
            app.ssh_client = lambda ip, password: nullcontext(decoder)
            output = StringIO()
            with patch("cli.Application", return_value=app), redirect_stdout(output):
                status = cli.main(
                    ["check-token", "--ip", "192.0.2.1", "--password", "test"]
                )
            self.assertEqual(status, 0)
            self.assertIn(TOKEN, output.getvalue())
            self.assertEqual(decoder.restarts, 1)

    def test_entrypoint_help_does_not_import_tkinter_or_ctk(self) -> None:
        script = """
import builtins
import runpy
import sys
original_import = builtins.__import__
def without_gui(name, *args, **kwargs):
    if name.split('.')[0] in {'ctk', 'customtkinter', 'tkinter'}:
        raise AssertionError('CLI imported GUI: ' + name)
    return original_import(name, *args, **kwargs)
builtins.__import__ = without_gui
sys.argv = ['main.py', '--help']
runpy.run_path('main.py', run_name='__main__')
"""
        result = subprocess.run(
            [sys.executable, "-B", "-c", script],
            cwd=PROJECT,
            capture_output=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b"check-token", result.stdout)

    def test_no_arguments_preserve_gui_entrypoint(self) -> None:
        with (
            patch("application.Application") as factory,
            patch.object(sys, "argv", ["main.py"]),
        ):
            runpy.run_path(str(PROJECT / "main.py"), run_name="__main__")
        factory.assert_called_once_with()
        factory.return_value.run.assert_called_once_with()

    def test_main_returns_130_on_cli_interrupt(self) -> None:
        app = Mock()
        app.check_token.side_effect = KeyboardInterrupt
        stderr = StringIO()
        with (
            patch("cli.Application", return_value=app),
            patch.object(
                sys,
                "argv",
                ["main.py", "check-token", "--ip", "192.0.2.1", "--password", "test"],
            ),
            redirect_stderr(stderr),
            self.assertRaises(SystemExit) as error,
        ):
            runpy.run_path(str(PROJECT / "main.py"), run_name="__main__")
        self.assertEqual(error.exception.code, 130)
        self.assertIn("Przerwano", stderr.getvalue())
        app.close.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
