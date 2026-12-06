"""Prawdziwy Chrome: baner znika lub jest podmieniany tuż przed kliknięciem.

Uruchom: uv run python tests/browser_cookie_smoke.py
Używa wyłącznie lokalnego serwera; nie łączy się z dekoderem.
"""

import sys
from http.server import ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import patch

from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webelement import WebElement

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import application  # noqa: E402
from browser_smoke import Pages  # noqa: E402


def main() -> None:
    server = ThreadingHTTPServer(("127.0.0.1", 0), Pages)
    Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    mail_url_patch = patch.object(
        application.config, "TEMP_MAIL_URL", base + "/mail"
    )
    target_url_patch = patch.object(
        application.config, "TARGET_SITE_URL", base + "/target"
    )
    mail_url_patch.start()
    target_url_patch.start()
    app = application.Application(gui=False)
    app.VERIFICATION_TIMEOUT = 5
    original_click = WebElement.click
    expected_emails = []

    try:
        app.driver = app.create_browser(headless=True)
        for scenario in ("visible", "disappears-before-click", "replaced-before-click"):
            email = app.setup_mail()
            mailbox_tab = app.driver.current_window_handle
            app.driver.switch_to.new_window("tab")
            changed = False

            def click(element: WebElement) -> None:
                nonlocal changed
                if element.get_attribute("id") == "wt-cli-accept-all-btn" and not changed:
                    changed = True
                    if scenario == "disappears-before-click":
                        app.driver.execute_script(
                            "arguments[0].style.display = 'none';", element
                        )
                    elif scenario == "replaced-before-click":
                        app.driver.execute_script(
                            "arguments[0].replaceWith(arguments[0].cloneNode(true));",
                            element,
                        )
                return original_click(element)

            # Zmiana DOM następuje po sprawdzeniu gotowości, przed prawdziwym click.
            with patch.object(WebElement, "click", click):
                app.send_request(email)

            expected_emails.append(email)
            assert changed, f"Cookie button was not exercised: {scenario}"
            assert app.driver.find_element(By.ID, "trial-email").get_attribute("value") == email
            assert "ok" in app.driver.find_element(By.ID, "trial-msg").get_attribute("class").split()
            assert Pages.requests == expected_emails, "Form must be submitted exactly once"
            assert Pages.ad_visits == 0
            app.driver.close()
            app.driver.switch_to.window(mailbox_tab)
            print(f"Cookie transition {scenario}: OK", flush=True)
    finally:
        app.close()
        target_url_patch.stop()
        mail_url_patch.stop()
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
