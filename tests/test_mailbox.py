"""Regresje wykrywania i klikania maila bez przeladowywania skrzynki."""

import unittest
from unittest.mock import Mock, patch

from selenium.common.exceptions import StaleElementReferenceException, TimeoutException

from application import Application


TOKEN = (
    "[reader]\nprotocol=cccam\ndevice=example.test,12000\nuser=test\npassword=test\n"
)


class MailboxTests(unittest.TestCase):
    def setUp(self) -> None:
        with patch("ctk.App"):
            self.app = Application()
        self.app.driver = Mock()
        self.app.driver.current_url = "https://temp-mail.org/en/"
        self.app.MAIL_TIMEOUT = 2
        self.app.read_message_token = Mock(return_value=TOKEN)

    def link(
        self,
        text: str,
        url: str = "https://temp-mail.org/en/view/message-1",
        sender: str | None = None,
        classes: str = "",
        message_id: str | None = "fixture-mail-id",
    ) -> Mock:
        link = Mock()
        link.text = text
        link.get_attribute.side_effect = lambda name: {
            "href": url,
            "class": classes,
            "data-mail-id": message_id,
        }.get(name)
        link.find_elements.return_value = [] if sender is None else [Mock(text=sender)]
        link.is_displayed.return_value = True
        link.is_enabled.return_value = True
        return link

    def test_clicks_mail_with_ccc_in_sender_outside_subject_link(self) -> None:
        link = self.link(
            "Your configuration", sender="CcCam Support Your configuration"
        )
        self.app.driver.find_elements.return_value = [link]
        self.assertEqual(self.app.get_token_from_email(), TOKEN)
        link.click.assert_called_once_with()
        self.app.driver.get.assert_not_called()
        self.app.driver.refresh.assert_not_called()

    def test_real_message_with_nu_reward_class_is_opened(self) -> None:
        self.app.MAIL_TIMEOUT = 0.02
        link = self.link(
            "Your CCcam.eu trial is ready",
            sender='"CCcam.eu" server@cccam.eu Your CCcam.eu trial is ready',
            classes="viewLink title-subject nu-reward",
        )
        self.app.driver.find_elements.return_value = [link]
        self.assertEqual(self.app.get_token_from_email(), TOKEN)
        link.click.assert_called_once_with()

    def test_accepts_existing_mixed_case_subject_without_viewlink_class(self) -> None:
        link = self.link("Your cCc configuration")
        self.app.driver.find_elements.return_value = [link]
        self.assertEqual(self.app.get_token_from_email(), TOKEN)
        link.click.assert_called_once_with()

    def test_skips_ads_external_links_unrelated_and_hidden_messages(self) -> None:
        ad = self.link(
            "CCC advertisement", classes="viewLink nu-reward", message_id=None
        )
        external = self.link("CCC", "https://example.org/scam")
        unrelated = self.link("Newsletter")
        hidden = self.link("CCC hidden")
        hidden.is_displayed.return_value = False
        valid = self.link("CCC configuration")
        self.app.driver.find_elements.return_value = [
            ad,
            external,
            unrelated,
            hidden,
            valid,
        ]
        self.assertEqual(self.app.get_token_from_email(), TOKEN)
        for ignored in (ad, external, unrelated, hidden):
            ignored.click.assert_not_called()
        valid.click.assert_called_once_with()

    def test_ignores_javascript_template_even_with_ccc_and_mail_id(self) -> None:
        template = self.link("CCC template", "javascript:void(0);", message_id="")
        valid = self.link("CCC configuration", classes="viewLink nu-reward")
        self.app.driver.find_elements.return_value = [template, valid]
        self.assertEqual(self.app.get_token_from_email(), TOKEN)
        template.click.assert_not_called()
        valid.click.assert_called_once_with()

    def test_waits_for_asynchronous_mail_without_refresh(self) -> None:
        link = self.link("CCC arrived")
        self.app.driver.find_elements.side_effect = [[], [link]]
        self.assertEqual(self.app.get_token_from_email(), TOKEN)
        self.app.driver.refresh.assert_not_called()
        link.click.assert_called_once_with()

    def test_retries_when_inbox_replaces_link_before_click(self) -> None:
        link = self.link("CCC configuration")
        link.click.side_effect = [StaleElementReferenceException(), None]
        self.app.driver.find_elements.return_value = [link]
        self.assertEqual(self.app.get_token_from_email(), TOKEN)
        self.assertEqual(link.click.call_count, 2)
        self.app.read_message_token.assert_called_once()

    def test_checks_next_matching_mail_after_incomplete_message(self) -> None:
        first = self.link("CCC notice")
        second = self.link(
            "CCC configuration", "https://temp-mail.org/en/view/message-2"
        )
        self.app.driver.find_elements.return_value = [first, second]
        self.app.read_message_token.side_effect = [TimeoutException(), TOKEN]
        self.assertEqual(self.app.get_token_from_email(), TOKEN)
        first.click.assert_called_once_with()
        second.click.assert_called_once_with()
        self.app.driver.get.assert_called_once_with("https://temp-mail.org/en/")
        self.app.driver.refresh.assert_not_called()

    def test_missing_matching_mail_has_timeout_and_does_not_refresh(self) -> None:
        self.app.MAIL_TIMEOUT = 0.01
        link = self.link("Newsletter")
        self.app.driver.find_elements.return_value = [link]
        with self.assertRaises(TimeoutException):
            self.app.get_token_from_email()
        self.app.read_message_token.assert_not_called()
        self.app.driver.refresh.assert_not_called()
        link.click.assert_not_called()

    def test_closing_app_cancels_mail_wait(self) -> None:
        self.app.closing = True
        with self.assertRaisesRegex(RuntimeError, "Anulowano"):
            self.app.get_token_from_email()
        self.app.read_message_token.assert_not_called()


if __name__ == "__main__":
    unittest.main()
