"""Regresje banera cookies zmienianego pomiędzy oczekiwaniem a kliknięciem."""

import unittest
from unittest.mock import Mock

from selenium.common.exceptions import (
    ElementClickInterceptedException,
    ElementNotInteractableException,
    InvalidSessionIdException,
    NoSuchElementException,
    StaleElementReferenceException,
)
from selenium.webdriver.support.ui import WebDriverWait

from application import Application


class CookieConsentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.app = Application(gui=False)
        self.app.driver = Mock()
        self.button = self.app.driver.find_element.return_value
        self.button.is_displayed.return_value = True
        self.button.is_enabled.return_value = True
        # Ten sam WebDriverWait, krótszy czas tylko dla testów.
        self.app.wait_until = lambda condition, timeout=None: WebDriverWait(
            self.app.driver,
            0.03,
            poll_frequency=0.001,
            ignored_exceptions=(StaleElementReferenceException,),
        ).until(condition)

    def test_clicks_visible_banner(self) -> None:
        self.app.accept_cookies()
        self.button.click.assert_called_once_with()

    def test_missing_banner_is_optional(self) -> None:
        self.app.driver.find_element.side_effect = NoSuchElementException()
        self.app.accept_cookies()
        self.button.click.assert_not_called()

    def test_hidden_banner_is_not_clicked(self) -> None:
        self.button.is_displayed.return_value = False
        self.app.accept_cookies()
        self.button.click.assert_not_called()

    def test_disabled_banner_is_not_clicked(self) -> None:
        self.button.is_enabled.return_value = False
        self.app.accept_cookies()
        self.button.click.assert_not_called()

    def test_banner_disappearing_before_click_does_not_abort_action(self) -> None:
        def disappear() -> None:
            self.button.is_displayed.return_value = False
            raise ElementNotInteractableException()

        self.button.click.side_effect = disappear
        self.app.accept_cookies()
        self.button.click.assert_called_once_with()

    def test_temporarily_intercepted_click_is_retried(self) -> None:
        self.button.click.side_effect = [ElementClickInterceptedException(), None]
        self.app.accept_cookies()
        self.assertEqual(self.button.click.call_count, 2)

    def test_replaced_banner_is_found_again(self) -> None:
        self.button.click.side_effect = [StaleElementReferenceException(), None]
        self.app.accept_cookies()
        self.assertEqual(self.button.click.call_count, 2)

    def test_closed_browser_error_is_not_silenced(self) -> None:
        self.button.click.side_effect = InvalidSessionIdException()
        with self.assertRaises(InvalidSessionIdException):
            self.app.accept_cookies()


if __name__ == "__main__":
    unittest.main()
