"""Local checks without external services or device writes."""

import unittest
from unittest.mock import DEFAULT, Mock, patch
from pathlib import Path
from tempfile import TemporaryDirectory

import requests
from selenium.common.exceptions import TimeoutException

import application
import server


class UpdateServerTests(unittest.TestCase):
    def setUp(self):
        self.app = server.create_app()
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    def test_current_version_needs_no_update(self):
        response = self.client.get("/", query_string={"version": server.LATEST_VERSION})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"update": "Brak aktualizacji"})

    def test_newer_version_needs_no_update(self):
        response = self.client.get("/?version=99.0.0")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"update": "Brak aktualizacji"})

    def test_old_version_downloads_update(self):
        with patch("server.send_file", return_value="executable") as send:
            response = self.client.get("/?version=1.0.0")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, b"executable")
        expected_path = Path(server.__file__).resolve().parent / "dist" / "main.exe"
        send.assert_called_once_with(expected_path, as_attachment=True)

    def test_no_version_downloads_update(self):
        with patch("server.send_file", return_value="executable") as send:
            self.assertEqual(self.client.get("/").status_code, 200)
        expected_path = Path(server.__file__).resolve().parent / "dist" / "main.exe"
        send.assert_called_once_with(expected_path, as_attachment=True)

    def test_missing_update_returns_404(self):
        with patch("server.send_file", side_effect=FileNotFoundError):
            response = self.client.get("/?version=1.0.0")
        self.assertEqual(response.status_code, 404)
        self.assertIn("update", response.get_json())

    def test_invalid_version_returns_400(self):
        self.assertEqual(self.client.get("/?version=invalid").status_code, 400)

    def test_version_comparison_is_numeric(self):
        self.assertGreater(
            server.parse_version("1.10.0"), server.parse_version("1.9.9")
        )

    def test_trailing_zero_version_components_are_equivalent(self):
        self.assertEqual(server.parse_version("1.1.1"), server.parse_version("1.1.1.0"))


class DeviceAvailabilityTests(unittest.TestCase):
    def setUp(self):
        with patch("ctk.App"):
            self.application = application.Application()

    def test_reachable_device(self):
        with patch("application.socket.create_connection") as connect:
            self.assertTrue(self.application.check_ssh("192.0.2.1"))
        connect.assert_called_once_with(("192.0.2.1", 22), timeout=5)

    def test_unreachable_device(self):
        with patch(
            "application.socket.create_connection", side_effect=ConnectionRefusedError
        ):
            self.assertFalse(self.application.check_ssh("192.0.2.1"))

    def test_connection_error(self):
        with patch(
            "application.socket.create_connection", side_effect=OSError("unavailable")
        ):
            self.assertFalse(self.application.check_ssh("192.0.2.1"))


class ApplicationWorkflowTests(unittest.TestCase):
    def setUp(self):
        with patch("ctk.App"):
            self.app = application.Application()
        methods = patch.multiple(
            self.app,
            check_ssh=DEFAULT,
            create_browser=DEFAULT,
            setup_mail=DEFAULT,
            send_request=DEFAULT,
            get_token_from_email=DEFAULT,
            setup_ssh=DEFAULT,
        )
        self.actions = methods.start()
        self.addCleanup(methods.stop)
        self.actions["check_ssh"].return_value = True
        self.actions["setup_mail"].return_value = "mail@example.test"
        self.actions["get_token_from_email"].return_value = "test configuration"

    def test_successful_action_updates_device_and_closes_browser(self):
        self.app.run_selenium("192.0.2.1", "password")
        self.actions["setup_ssh"].assert_called_once_with(
            "test configuration", "192.0.2.1", "password"
        )
        self.actions["create_browser"].return_value.quit.assert_called_once_with()

    def test_missing_token_skips_device_update_and_closes_browser(self):
        self.actions["get_token_from_email"].return_value = ""
        with self.assertRaisesRegex(RuntimeError, "tokena"):
            self.app.run_selenium("192.0.2.1", "password")
        self.actions["setup_ssh"].assert_not_called()
        self.actions["create_browser"].return_value.quit.assert_called_once_with()

    def test_browser_error_skips_device_update_and_closes_browser(self):
        self.actions["setup_mail"].side_effect = RuntimeError("mail unavailable")
        with self.assertRaisesRegex(RuntimeError, "mail unavailable"):
            self.app.run_selenium("192.0.2.1", "password")
        self.actions["setup_ssh"].assert_not_called()
        self.actions["create_browser"].return_value.quit.assert_called_once_with()
        self.assertIsNone(self.app.driver)

    def test_unavailable_device_does_not_start_browser(self):
        self.actions["check_ssh"].return_value = False
        with self.assertRaisesRegex(RuntimeError, "niedostępne"):
            self.app.run_selenium("192.0.2.1", "password")
        self.actions["create_browser"].assert_not_called()
        self.actions["setup_ssh"].assert_not_called()

    def test_browser_is_closed_before_ssh(self):
        def verify_closed(*args):
            self.assertIsNone(self.app.driver)
            self.actions["create_browser"].return_value.quit.assert_called_once_with()

        self.actions["setup_ssh"].side_effect = verify_closed
        self.app.run_selenium("192.0.2.1", "password")

    def test_repeated_close_does_not_quit_browser_twice(self):
        driver = self.app.driver = Mock()
        self.app.close_browser()
        self.app.close_browser()
        driver.quit.assert_called_once_with()
        self.assertIsNone(self.app.driver)

    def test_window_is_destroyed_even_when_browser_close_fails(self):
        self.app.driver = Mock()
        self.app.driver.quit.side_effect = OSError("browser already closed")
        self.app.close()
        self.app.window.destroy.assert_called_once_with()
        self.assertIsNone(self.app.driver)


class BrowserFormTests(unittest.TestCase):
    def setUp(self):
        with patch("ctk.App"):
            self.app = application.Application()
        self.app.driver = Mock()
        self.app.driver.find_elements.return_value = [
            Mock(get_attribute=Mock(return_value="verified"))
        ]
        self.status = self.app.driver.find_element.return_value
        self.status.get_attribute.return_value = "show ok"
        self.elements = {}

        def element(by, value, timeout=None):
            return self.elements.setdefault(value, Mock())

        def wait(condition, timeout=None, message=""):
            result = condition(self.app.driver)
            if not result:
                raise TimeoutException(message)
            return result

        self.app.wait_for = element
        self.app.wait_until = wait

    def test_form_sends_email_and_checks_response(self):
        self.app.send_request("mail@example.test")
        self.elements["trial-email"].clear.assert_called_once_with()
        self.elements["trial-email"].send_keys.assert_called_once_with(
            "mail@example.test"
        )
        self.elements["trial-submit"].click.assert_called_once_with()

    def test_unverified_form_is_not_submitted(self):
        self.app.driver.find_elements.return_value = []
        with self.assertRaises(TimeoutException):
            self.app.send_request("mail@example.test")
        self.assertNotIn("trial-submit", self.elements)

    def test_server_rejection_is_reported(self):
        self.status.get_attribute.return_value = "show err"
        self.status.text = "Active trial already exists"
        with self.assertRaisesRegex(RuntimeError, "Active trial"):
            self.app.send_request("mail@example.test")


VALID_TOKEN = "[reader]\nprotocol = cccam\ndevice = example.test,12000\nuser = test\npassword = secret\n"


class TokenValidationTests(unittest.TestCase):
    def test_multiple_readers_are_preserved(self):
        token = VALID_TOKEN + "\n" + VALID_TOKEN.replace("user = test", "user = second")
        self.assertEqual(
            application.Application.validate_token(token).count("[reader]"), 2
        )

    def test_empty_or_incomplete_configuration_is_rejected(self):
        for token in (
            "",
            "not configuration",
            "[reader]\nprotocol=cccam",
            VALID_TOKEN.replace("password = secret", ""),
        ):
            with self.subTest(token=token):
                with self.assertRaises(ValueError):
                    application.Application.validate_token(token)

    def test_invalid_first_reader_is_not_hidden_by_valid_second_reader(self):
        with self.assertRaises(ValueError):
            application.Application.validate_token(
                "[reader]\nprotocol=cccam\n" + VALID_TOKEN
            )


class DeviceConfigurationTests(unittest.TestCase):
    def setUp(self):
        with patch("ctk.App"):
            self.app = application.Application()
        connection = patch.object(self.app, "ssh_client")
        self.client = connection.start().return_value.__enter__.return_value
        self.addCleanup(connection.stop)
        self.sftp = self.client.open_sftp.return_value.__enter__.return_value
        self.sftp.readlink.side_effect = OSError("not a symlink")
        self.sftp.stat.return_value.st_mode = 0o640
        self.file = self.sftp.open.return_value.__enter__.return_value
        self.file.read.return_value = VALID_TOKEN.encode("utf-8")
        self.stdout = Mock()
        self.stdout.read.return_value = b"restarted"
        self.stdout.channel.recv_exit_status.return_value = 0
        self.stderr = Mock()
        self.stderr.read.return_value = b""
        self.client.exec_command.return_value = (Mock(), self.stdout, self.stderr)

    def test_configuration_is_written_before_restart(self):
        self.app.setup_ssh(VALID_TOKEN, "192.0.2.1", "password")
        self.file.write.assert_called_once_with(VALID_TOKEN)
        temporary = self.sftp.open.call_args_list[0].args[0]
        self.assertNotEqual(temporary, application.config.OSCAM_CONF_PATH)
        self.sftp.chmod.assert_called_once_with(temporary, 0o640)
        self.assertIn("cp -p", self.client.exec_command.call_args_list[0].args[0])
        self.assertIn(".bak", self.client.exec_command.call_args_list[0].args[0])
        self.client.exec_command.assert_any_call(
            application.config.RESTART_SOFTCAM_COMMAND,
            timeout=self.app.NETWORK_TIMEOUT,
        )
        self.app.window.log_message.assert_any_call(
            f"Token zapisany i sprawdzony: {application.config.OSCAM_CONF_PATH}. Softcam uruchomiony ponownie.",
            "green",
        )

    def test_restart_failure_is_reported(self):
        self.stdout.channel.recv_exit_status.return_value = 1
        self.stderr.read.return_value = b"restart failed"
        good = Mock()
        good.read.return_value = b""
        good.channel.recv_exit_status.return_value = 0
        self.client.exec_command.side_effect = [
            (Mock(), good, good),
            (Mock(), self.stdout, self.stderr),
        ]
        with self.assertRaisesRegex(RuntimeError, "restart failed"):
            self.app.setup_ssh(VALID_TOKEN, "192.0.2.1", "password")
        self.app.window.log_message.assert_not_called()

    def test_token_read_uses_same_configuration_path(self):
        self.file.read.return_value = b"saved configuration"
        self.app.check_token("192.0.2.1", "password")
        self.client.open_sftp.return_value.__enter__.return_value.open.assert_called_once_with(
            application.config.OSCAM_CONF_PATH, "r"
        )
        self.app.window.log_message.assert_called_once_with(
            f"Zawartość pliku {application.config.OSCAM_CONF_PATH}:\nsaved configuration", None
        )


class RepeatedRunTests(unittest.TestCase):
    setUp = ApplicationWorkflowTests.setUp

    def test_next_run_after_failure_has_new_browser_and_local_data(self):
        first, second = Mock(), Mock()
        self.actions["create_browser"].side_effect = [first, second]
        self.actions["setup_mail"].side_effect = [
            RuntimeError("temporary failure"),
            "fresh@example.test",
        ]
        with self.assertRaisesRegex(RuntimeError, "temporary failure"):
            self.app.run_selenium("192.0.2.1", "password")
        self.app.run_selenium("192.0.2.1", "password")
        first.quit.assert_called_once_with()
        second.quit.assert_called_once_with()
        self.actions["send_request"].assert_called_once_with("fresh@example.test")
        self.actions["setup_ssh"].assert_called_once_with(
            "test configuration", "192.0.2.1", "password"
        )
        self.assertIsNone(self.app.driver)

    def test_browser_cleanup_error_does_not_hide_original_error(self):
        self.actions["setup_mail"].side_effect = RuntimeError("mail unavailable")
        self.actions["create_browser"].return_value.quit.side_effect = OSError(
            "cleanup failed"
        )
        with self.assertRaisesRegex(RuntimeError, "mail unavailable"):
            self.app.run_selenium("192.0.2.1", "password")
        self.assertIsNone(self.app.driver)

    def test_close_prevents_device_write(self):
        def token_after_close():
            self.app.closing = True
            return "test configuration"

        self.actions["get_token_from_email"].side_effect = token_after_close
        with self.assertRaisesRegex(RuntimeError, "Anulowano"):
            self.app.run_selenium("192.0.2.1", "password")
        self.actions["setup_ssh"].assert_not_called()


class InterruptedWriteTests(unittest.TestCase):
    setUp = DeviceConfigurationTests.setUp

    def test_transfer_failure_does_not_replace_device_file(self):
        self.file.write.side_effect = OSError("connection lost")
        with self.assertRaisesRegex(OSError, "connection lost"):
            self.app.setup_ssh(VALID_TOKEN, "192.0.2.1", "password")
        self.client.exec_command.assert_not_called()
        self.sftp.remove.assert_called_once()

    def test_invalid_token_does_not_open_device_file(self):
        with self.assertRaises(ValueError):
            self.app.setup_ssh("", "192.0.2.1", "password")
        self.sftp.open.assert_not_called()
        self.client.exec_command.assert_not_called()


class DownloadTests(unittest.TestCase):
    def setUp(self):
        with patch("ctk.App"):
            self.app = application.Application()
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.project_dir = Path(directory.name)
        project_dir_patch = patch.object(
            application.config, "PROJECT_DIR", self.project_dir
        )
        project_dir_patch.start()
        self.addCleanup(project_dir_patch.stop)
        self.path = self.project_dir / f"main{application.config.VERSION}.exe"
        self.path.write_bytes(b"MZold")
        request = patch("application.requests.get")
        self.response = request.start().return_value.__enter__.return_value
        self.addCleanup(request.stop)
        self.response.headers = {"Content-Type": "application/octet-stream"}

    def test_success_replaces_old_download(self):
        self.response.iter_content.return_value = [b"MZnew"]
        self.app.download_update()
        self.assertEqual(self.path.read_bytes(), b"MZnew")
        self.assertEqual(list(self.project_dir.glob("*.part")), [])

    def test_interrupted_download_preserves_previous_file(self):
        def interrupted():
            yield b"MZpartial"
            raise requests.ConnectionError("connection lost")

        self.response.iter_content.return_value = interrupted()
        with self.assertRaises(requests.ConnectionError):
            self.app.download_update()
        self.assertEqual(self.path.read_bytes(), b"MZold")
        self.assertEqual(list(self.project_dir.glob("*.part")), [])

    def test_html_instead_of_executable_is_rejected(self):
        self.response.iter_content.return_value = [b"<html>server error</html>"]
        with self.assertRaises(ValueError):
            self.app.download_update()
        self.assertEqual(self.path.read_bytes(), b"MZold")

    def test_no_update_does_not_change_download(self):
        self.response.headers = {"Content-Type": "application/json; charset=utf-8"}
        self.response.json.return_value = {"update": "Brak aktualizacji"}
        self.app.download_update()
        self.assertEqual(self.path.read_bytes(), b"MZold")


class MailboxPageTests(unittest.TestCase):
    def setUp(self):
        with patch("ctk.App"):
            self.app = application.Application()
        self.app.driver = Mock()

    def test_mailbox_page_is_allowed(self):
        self.app.driver.current_url = "https://temp-mail.org/en/view/message"
        self.app.check_mail_page()

    def test_www_mailbox_page_is_allowed(self):
        self.app.driver.current_url = "https://www.temp-mail.org/en/"
        self.app.check_mail_page()

    def test_advertisement_redirect_is_rejected(self):
        self.app.driver.current_url = "https://advertisement.example/"
        with self.assertRaisesRegex(RuntimeError, "przekierował"):
            self.app.check_mail_page()


class ActiveConfigurationTests(unittest.TestCase):
    def setUp(self):
        with patch("ctk.App"):
            self.app = application.Application()
        self.sftp = Mock()

    def test_configuration_follows_active_profile(self):
        self.sftp.readlink.return_value = "/etc/init.d/softcam.oscam-cccam-trial"
        self.assertEqual(
            self.app.oscam_config_path(self.sftp),
            "/etc/tuxbox/config/oscam-cccam-trial/oscam.server",
        )

    def test_legacy_flat_configuration_is_supported(self):
        self.sftp.readlink.side_effect = OSError("not a symlink")
        self.assertEqual(
            self.app.oscam_config_path(self.sftp),
            application.config.OSCAM_CONF_PATH,
        )

    def test_missing_active_configuration_is_not_replaced_by_guess(self):
        self.sftp.readlink.return_value = "softcam.oscam-emu"
        self.sftp.stat.side_effect = FileNotFoundError
        with self.assertRaises(FileNotFoundError):
            self.app.oscam_config_path(self.sftp)
        self.sftp.stat.assert_called_once_with(
            "/etc/tuxbox/config/oscam-emu/oscam.server"
        )


class MessageProcessingTests(unittest.TestCase):
    def test_greeting_and_footer_are_removed(self):
        text = (
            "Hello!\nYour OSCam configuration:\n"
            + VALID_TOKEN
            + "\nThank you!\nUnsubscribe"
        )
        self.assertEqual(application.Application.extract_token(text), VALID_TOKEN)

    def test_multiple_readers_and_nonbreaking_spaces(self):
        text = (
            "First server\n"
            + VALID_TOKEN
            + "\nSecond server\n"
            + VALID_TOKEN.replace("user = test", "user = second")
        )
        token = application.Application.extract_token(text.replace(" = ", "\xa0=\xa0"))
        self.assertEqual(token.count("[reader]"), 2)
        self.assertIn("user = second", token)

    def test_unrelated_mail_is_rejected(self):
        with self.assertRaises(ValueError):
            application.Application.extract_token("Welcome to our newsletter")

    def test_incomplete_reader_is_rejected(self):
        with self.assertRaises(ValueError):
            application.Application.extract_token(
                "Configuration:\n[reader]\nprotocol=cccam\nRegards"
            )


class VerifiedDeviceWriteTests(unittest.TestCase):
    setUp = DeviceConfigurationTests.setUp

    def test_readback_mismatch_prevents_restart(self):
        self.file.read.return_value = b"unexpected content"
        with self.assertRaisesRegex(RuntimeError, "nie zgadza"):
            self.app.setup_ssh(VALID_TOKEN, "192.0.2.1", "password")
        self.assertEqual(self.client.exec_command.call_count, 1)
        self.assertNotIn(
            application.config.RESTART_SOFTCAM_COMMAND,
            self.client.exec_command.call_args.args[0],
        )


if __name__ == "__main__":
    unittest.main()
