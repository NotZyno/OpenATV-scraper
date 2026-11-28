"""Zamykanie po przerwaniu i zachowanie diagnostyki pozostalych bledow."""

import unittest
from unittest.mock import Mock, patch

import application
import ctk


class RunShutdownTests(unittest.TestCase):
    def setUp(self) -> None:
        with patch("ctk.App"):
            self.app = application.Application()
        self.driver = self.app.driver = Mock()

    def test_normal_loop_exit_closes_app_and_browser(self) -> None:
        self.app.run()
        self.assertTrue(self.app.closing)
        self.driver.quit.assert_called_once_with()
        self.app.window.destroy.assert_called_once_with()

    def test_keyboard_interrupt_propagates_after_cleanup(self) -> None:
        self.app.window.mainloop.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.app.run()
        self.assertTrue(self.app.closing)
        self.driver.quit.assert_called_once_with()
        self.app.window.destroy.assert_called_once_with()

    def test_other_exception_propagates_after_cleanup(self) -> None:
        self.app.window.mainloop.side_effect = RuntimeError("GUI failure")
        with self.assertRaisesRegex(RuntimeError, "GUI failure"):
            self.app.run()
        self.driver.quit.assert_called_once_with()
        self.app.window.destroy.assert_called_once_with()


class CallbackInterruptTests(unittest.TestCase):
    def setUp(self) -> None:
        self.window = ctk.App.__new__(ctk.App)

    def test_keyboard_interrupt_requests_loop_exit_without_traceback(self) -> None:
        with (
            patch.object(ctk.App, "quit") as quit_loop,
            patch("customtkinter.CTk.report_callback_exception") as report,
        ):
            self.window.report_callback_exception(
                KeyboardInterrupt, KeyboardInterrupt(), None
            )
        quit_loop.assert_called_once_with()
        report.assert_not_called()

    def test_other_callback_errors_keep_standard_reporting(self) -> None:
        error = ValueError("callback failure")
        with (
            patch.object(ctk.App, "quit") as quit_loop,
            patch("customtkinter.CTk.report_callback_exception") as report,
        ):
            self.window.report_callback_exception(ValueError, error, None)
        quit_loop.assert_not_called()
        report.assert_called_once_with(ValueError, error, None)


if __name__ == "__main__":
    unittest.main()
