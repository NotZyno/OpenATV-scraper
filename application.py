"""Logika aplikacji OpenATV."""

from __future__ import annotations

import configparser
import json
import re
import socket
import sys
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager, suppress
from pathlib import Path, PurePosixPath
from shlex import quote
from tempfile import NamedTemporaryFile
from typing import TYPE_CHECKING, Literal, TypeVar
from urllib.parse import urlsplit
from uuid import uuid4

import paramiko
import requests
import undetected_chromedriver as uc
from selenium.common.exceptions import (
    ElementClickInterceptedException,
    ElementNotInteractableException,
    NoSuchFrameException,
    StaleElementReferenceException,
    TimeoutException,
    WebDriverException,
)
from selenium.webdriver.common.by import By
from selenium.webdriver.common.selenium_manager import SeleniumManager
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

import config

if TYPE_CHECKING:
    from ctk import App


# wait_until() zwraca taki typ wyniku, jaki zwróci przekazany warunek.
Result = TypeVar("Result")


class Application:
    OSCAM_CONF_PATH = "/etc/tuxbox/config/oscam.server"
    RESTART_SOFTCAM_COMMAND = "/etc/init.d/softcam restart"
    TEMP_MAIL_URL = "https://temp-mail.org/en/"
    TARGET_SITE_URL = "https://cccam.eu/"
    PROJECT_DIR = Path(__file__).resolve().parent

    IP = config.IP
    PORT = config.PORT
    PASSWORD = config.PASSWORD

    WAIT_TIMEOUT = 20
    MAIL_TIMEOUT = 120
    VERIFICATION_TIMEOUT = 120
    NETWORK_TIMEOUT = 30

    # Uruchamianie i zamykanie

    def __init__(self, gui: bool = True) -> None:
        self.driver = None
        self.closing = False
        self.window: App | None = None

        if gui:
            from ctk import App

            self.window = App(self.run_selenium, self.check_token, self.download_update, password=self.PASSWORD, ip=self.IP)
            self.window.protocol("WM_DELETE_WINDOW", self.close)

    def run(self) -> None:
        if self.window is None:
            raise RuntimeError("Tryb CLI uruchom przez polecenia main.py --help.")

        try:
            self.window.mainloop()
        finally:
            self.close()

    def close(self) -> None:
        self.closing = True

        try:
            self.close_browser()
        finally:
            if self.window is not None:
                self.window.destroy()

    def check_open(self) -> None:
        if self.closing:
            raise RuntimeError("Anulowano: aplikacja jest zamykana.")

    def log_message(self, message: str, color: str | None = None) -> None:
        if self.window is None:
            print(message, flush=True)
        else:
            self.window.log_message(message, color)

    # Główny przebieg

    def run_selenium(self, ip: str, password: str, headless: bool = False) -> None:
        """Pobiera token z poczty i zapisuje go na dekoderze."""
        self.check_open()

        try:
            if not self.check_ssh(ip):
                raise RuntimeError("Urządzenie jest niedostępne przez SSH.")

            self.driver = self.create_browser(headless=headless)
            self.check_open()

            email = self.setup_mail()
            mailbox_tab = self.driver.current_window_handle

            self.driver.switch_to.new_window("tab")
            self.send_request(email)

            self.driver.switch_to.window(mailbox_tab)
            token = self.get_token_from_email()
            if not token:
                raise RuntimeError("Nie udało się pobrać tokena z maila.")

            # Po pobraniu tokena Chrome nie jest już potrzebny do zapisu przez SSH.
            self.close_browser()
            self.check_open()

            self.log_message("Aktualizuję konfigurację przez SSH.", "green")
            self.setup_ssh(token, ip, password)
        finally:
            self.close_browser()

    # Przeglądarka

    def create_browser(self, headless: bool = False) -> uc.Chrome:
        options = uc.ChromeOptions()
        options.add_argument("--start-maximized")
        options.page_load_strategy = "eager"

        if headless:
            options.add_argument("--headless=new")

        paths = SeleniumManager().binary_paths(["--browser", "chrome"])
        driver = uc.Chrome(
            options=options,
            driver_executable_path=paths["driver_path"],
            browser_executable_path=paths["browser_path"],
            use_subprocess=True,
        )

        driver.set_page_load_timeout(self.NETWORK_TIMEOUT)
        driver.set_script_timeout(self.NETWORK_TIMEOUT)

        return driver

    def close_browser(self) -> None:
        driver = self.driver
        self.driver = None

        if driver is None:
            return

        try:
            driver.quit()
        except (OSError, WebDriverException) as error:
            # Błąd zamykania nie powinien przesłonić wyniku wykonanej akcji.
            self.log_message(f"Nie udało się zamknąć przeglądarki: {error}", "yellow")

    def wait_until(
        self,
        condition: Callable[[WebDriver], Result | Literal[False]],
        timeout: float | None = None,
        message: str = "",
    ) -> Result:
        """Sprawdza warunek aż zwróci wynik albo upłynie limit czasu."""
        if timeout is None:
            timeout = self.WAIT_TIMEOUT

        def ready(driver: WebDriver) -> Result | Literal[False]:
            self.check_open()
            return condition(driver)

        wait = WebDriverWait(
            self.driver,
            timeout,
            ignored_exceptions=(StaleElementReferenceException, NoSuchFrameException),
        )
        return wait.until(ready, message)

    def wait_for(self, by: str, value: str, timeout: float | None = None) -> WebElement:
        return self.wait_until(EC.element_to_be_clickable((by, value)), timeout)

    # Poczta

    def mail_hosts(self) -> tuple[str, str]:
        host = urlsplit(self.TEMP_MAIL_URL).hostname or ""
        return host, f"www.{host}"

    def protect_mailbox(self) -> None:
        """Blokuje reklamowe popupy i przekierowania przed skryptami strony."""
        hosts = json.dumps(self.mail_hosts())
        script = """
            (() => {
                if (!__HOSTS__.includes(location.hostname)) return;
                window.open = () => null;
                window.navigation.addEventListener('navigate', event => {
                    const target = new URL(event.destination.url);
                    if (target.origin !== location.origin && event.cancelable) {
                        event.preventDefault();
                    }
                });
            })();
        """.replace("__HOSTS__", hosts)
        self.driver.execute_cdp_cmd(
            "Page.addScriptToEvaluateOnNewDocument", {"source": script}
        )

    def check_mail_page(self) -> None:
        current_host = urlsplit(self.driver.current_url).hostname

        if current_host not in self.mail_hosts():
            raise RuntimeError(
                "Serwis pocztowy przekierował poza skrzynkę. Spróbuj ponownie później."
            )

    def setup_mail(self) -> str:
        self.log_message(
            "Czekam na adres skrzynki. Jeśli strona prosi o weryfikację, wykonaj ją w przeglądarce."
        )
        self.protect_mailbox()
        self.driver.get(self.TEMP_MAIL_URL)

        def mail_ready(driver: WebDriver) -> str | Literal[False]:
            self.check_mail_page()
            address = driver.find_element(By.ID, "mail").get_attribute("value")
            if not address or "@" not in address:
                return False

            return address.strip()

        return self.wait_until(
            mail_ready,
            timeout=self.VERIFICATION_TIMEOUT,
            message="Skrzynka nie udostępniła adresu email. Sprawdź stronę w przeglądarce.",
        )

    def accept_cookies(self) -> None:
        """Opcjonalny baner może zniknąć lub zmienić się tuż przed kliknięciem."""
        def accept(driver: WebDriver) -> bool:
            button = EC.element_to_be_clickable((By.ID, "wt-cli-accept-all-btn"))(driver)
            if not button:
                return False
            try:
                button.click()
            except (ElementNotInteractableException, ElementClickInterceptedException):
                return False
            return True

        try:
            self.wait_until(accept, timeout=2)
        except TimeoutException:
            pass

    def send_request(self, email: str) -> None:
        """Obsluguje aktualny formularz z weryfikacja Cloudflare Turnstile."""
        self.driver.get(self.TARGET_SITE_URL)
        self.accept_cookies()
        field = self.wait_for(By.ID, "trial-email")
        field.clear()
        field.send_keys(email)
        self.log_message(
            "Czekam na weryfikację strony. Jeśli trzeba, wykonaj ją w oknie przeglądarki."
        )

        def verified(driver: WebDriver) -> bool:
            fields = driver.find_elements(By.NAME, "cf-turnstile-response")
            return bool(fields and fields[0].get_attribute("value"))

        self.wait_until(
            verified,
            self.VERIFICATION_TIMEOUT,
            "Nie zakończono weryfikacji strony w wyznaczonym czasie.",
        )
        self.wait_for(By.ID, "trial-submit").click()

        def sent(driver: WebDriver) -> bool:
            status = driver.find_element(By.ID, "trial-msg")
            classes = status.get_attribute("class").split()
            if "err" in classes:
                raise RuntimeError(status.text or "Strona odrzuciła formularz.")
            return "ok" in classes

        self.wait_until(
            sent, self.NETWORK_TIMEOUT, "Strona nie potwierdziła wysłania wiadomości."
        )
        self.log_message("Formularz wysłany. Czekam na wiadomość.", "green")

    def find_ccc_message(
        self, opened_messages: set[str]
    ) -> WebElement | Literal[False]:
        """Znajduje widoczny link wiadomości z ccc w nadawcy lub temacie."""
        self.check_mail_page()

        links = self.driver.find_elements(
            By.CSS_SELECTOR, ".inbox-dataList a[data-mail-id][href]"
        )
        for link in links:
            if not link.is_displayed() or not link.is_enabled():
                continue

            rows = link.find_elements(By.XPATH, "ancestor::li[1]")
            if rows:
                message_text = rows[0].text
            else:
                message_text = link.text

            if "ccc" not in message_text.casefold():
                continue

            message_id = link.get_attribute("data-mail-id")
            if not message_id:
                continue

            message_url = link.get_attribute("href") or ""
            if message_url in opened_messages:
                continue

            parsed_url = urlsplit(message_url)
            if parsed_url.scheme not in ("http", "https"):
                continue
            if parsed_url.hostname not in self.mail_hosts():
                continue

            return link

        return False

    def get_token_from_email(self) -> str:
        """Otwiera pasujące maile, aż znajdzie poprawny token."""
        self.check_mail_page()

        inbox_url = self.driver.current_url
        opened_messages: set[str] = set()
        deadline = time.monotonic() + self.MAIL_TIMEOUT

        def next_message(driver: WebDriver) -> WebElement | Literal[False]:
            return self.find_ccc_message(opened_messages)

        self.log_message("Czekam na wiadomość z ccc w nadawcy lub temacie.")

        while time.monotonic() < deadline:
            remaining_time = deadline - time.monotonic()
            link = self.wait_until(
                next_message,
                remaining_time,
                "Nie znaleziono wiadomości z ccc w wyznaczonym czasie.",
            )

            try:
                message_url = link.get_attribute("href") or ""
                link.click()
            except StaleElementReferenceException:
                # Strona mogła wymienić wiersz wiadomości przed kliknięciem.
                continue

            opened_messages.add(message_url)
            self.log_message("Otwieram wiadomość z ccc i odczytuję token.")

            remaining_time = max(0, deadline - time.monotonic())
            message_timeout = min(self.WAIT_TIMEOUT, remaining_time)

            try:
                token = self.read_message_token(message_timeout)
            except TimeoutException:
                self.log_message(
                    "Wiadomość bez poprawnego tokena. Sprawdzam kolejne.", "yellow"
                )
                self.driver.get(inbox_url)
                continue

            self.log_message(
                "Token pobrany i sprawdzony. Przekazuję go do dekodera.", "green"
            )
            return token

        raise TimeoutException("Nie otrzymano poprawnego tokena w wyznaczonym czasie.")

    def find_token_in_document(self, driver: WebDriver) -> str | None:
        """Najpierw sprawdza bloki pre, potem starszą treść bez tych bloków."""
        texts = []
        for block in driver.find_elements(By.TAG_NAME, "pre"):
            block_text = block.get_attribute("textContent")
            if block_text:
                texts.append(block_text)

        body = driver.find_element(By.TAG_NAME, "body")
        texts.append(body.text)

        for text in texts:
            try:
                return self.extract_token(text)
            except ValueError:
                continue

        return None

    def read_message_token(self, timeout: float) -> str:
        def configuration_ready(driver: WebDriver) -> str | Literal[False]:
            self.check_mail_page()

            token = self.find_token_in_document(driver)
            if token:
                return token

            frames = driver.find_elements(By.CSS_SELECTOR, ".inbox-data-content iframe")
            for frame in frames:
                try:
                    driver.switch_to.frame(frame)
                    token = self.find_token_in_document(driver)
                    if token:
                        return token
                finally:
                    driver.switch_to.default_content()

            return False

        return self.wait_until(
            configuration_ready, timeout, "Wiadomość nie zawiera kompletnego tokena."
        )

    # Token

    @classmethod
    def extract_token(cls, text: str) -> str:
        """Wydziela sekcje reader, pomijając powitanie i stopkę maila."""
        reader_blocks = []
        reader_lines = []

        for line in text.replace("\xa0", " ").splitlines():
            line = line.strip()

            if line.lower() == "[reader]":
                if reader_lines:
                    reader_blocks.append("\n".join(reader_lines))
                reader_lines = ["[reader]"]
                continue

            if not reader_lines:
                continue

            if re.match(r"^[A-Za-z0-9_]+\s*=", line):
                reader_lines.append(line)
            elif line and not line.startswith(("#", ";")):
                reader_blocks.append("\n".join(reader_lines))
                reader_lines = []

        if reader_lines:
            reader_blocks.append("\n".join(reader_lines))

        token = "\n\n".join(reader_blocks)
        return cls.validate_token(token)

    @staticmethod
    def validate_token(token: str) -> str:
        """Sprawdza obecność sekcji reader i wymaganych pól przed zapisem."""
        token = token.strip()
        blocks = re.split(r"(?im)^\s*\[reader\]\s*$", token)

        if len(blocks) < 2 or blocks[0].strip():
            raise ValueError("Brak poprawnej konfiguracji [reader] w wiadomości.")

        required_fields = ("protocol", "device", "user", "password")

        for block in blocks[1:]:
            reader = configparser.RawConfigParser(strict=False)
            try:
                reader.read_string("[reader]\n" + block)
            except configparser.Error as error:
                raise ValueError("Nieprawidłowa konfiguracja [reader].") from error

            for field in required_fields:
                value = reader["reader"].get(field, "").strip()
                if not value:
                    raise ValueError(
                        "Niepełna konfiguracja [reader]: wymagane protocol, device, user i password."
                    )

        return token + "\n"

    # Dekoder i SSH

    def check_ssh(self, ip: str) -> bool:
        try:
            with socket.create_connection((ip, 22), timeout=5):
                return True
        except OSError:
            return False

    @contextmanager
    def ssh_client(self, ip: str, password: str) -> Iterator[paramiko.SSHClient]:
        with paramiko.SSHClient() as client:
            client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            client.connect(
                ip,
                username="root",
                password=password,
                timeout=10,
                auth_timeout=10,
                banner_timeout=10,
                look_for_keys=False,
                allow_agent=False,
            )
            yield client

    def execute_ssh(self, client: paramiko.SSHClient, command: str) -> str:
        _, stdout, stderr = client.exec_command(command, timeout=self.NETWORK_TIMEOUT)
        output = stdout.read().decode("utf-8", errors="replace").strip()
        error = stderr.read().decode("utf-8", errors="replace").strip()
        if stdout.channel.recv_exit_status() != 0:
            raise RuntimeError(error or f"Polecenie SSH nie powiodło się: {command}")
        return output

    def oscam_config_path(self, sftp: paramiko.SFTPClient) -> str:
        """Wybiera konfiguracje profilu wskazanego przez aktywny softcam."""
        try:
            profile = PurePosixPath(sftp.readlink("/etc/init.d/softcam")).name
        except OSError:
            profile = ""
        if profile.startswith("softcam."):
            profile = profile.removeprefix("softcam.")
            path = f"/etc/tuxbox/config/{profile}/oscam.server"
        else:
            path = self.OSCAM_CONF_PATH
        sftp.stat(path)
        return path

    def setup_ssh(self, token: str, ip: str, password: str) -> None:
        token = self.validate_token(token)
        self.check_open()

        with self.ssh_client(ip, password) as client:
            with client.open_sftp() as sftp:
                config_path = self.oscam_config_path(sftp)
                backup_path = config_path + ".bak"
                temporary_path = f"{config_path}.{uuid4().hex}.tmp"

                try:
                    # Maska pozostawia podstawowe uprawnienia oryginalnego pliku.
                    permissions = sftp.stat(config_path).st_mode & 0o777

                    with sftp.open(temporary_path, "w") as remote_file:
                        remote_file.write(token)
                        remote_file.flush()

                    sftp.chmod(temporary_path, permissions)
                    self.check_open()

                    replace_command = (
                        f"cp -p {quote(config_path)} {quote(backup_path)} && "
                        f"mv -f {quote(temporary_path)} {quote(config_path)} && sync"
                    )
                    self.execute_ssh(client, replace_command)

                    with sftp.open(config_path, "r") as remote_file:
                        saved_token = remote_file.read().decode("utf-8")

                    if saved_token != token:
                        raise RuntimeError(
                            "Zapisana konfiguracja nie zgadza się z tokenem. Kopia poprzedniej jest w pliku .bak."
                        )
                finally:
                    # Po udanej podmianie pliku tymczasowego już nie ma.
                    with suppress(OSError):
                        sftp.remove(temporary_path)

            restart_output = self.execute_ssh(client, self.RESTART_SOFTCAM_COMMAND)
            if restart_output:
                self.log_message(restart_output)

        self.log_message(
            f"Token zapisany i sprawdzony: {config_path}. Softcam uruchomiony ponownie.",
            "green",
        )

    def check_token(self, ip: str, password: str) -> None:
        with self.ssh_client(ip, password) as client:
            with client.open_sftp() as sftp:
                path = self.oscam_config_path(sftp)
                with sftp.open(path, "r") as file:
                    content = file.read().decode("utf-8")
        self.log_message(f"Zawartość pliku {path}:\n{content}")

    # Aktualizacje

    def download_update(self) -> None:
        update_path = self.PROJECT_DIR / f"main{config.VERSION}.exe"
        temporary_path: Path | None = None

        try:
            with requests.get(
                config.UPDATE_IP + f":{config.PORT}",
                params={"version": config.VERSION},
                stream=True,
                timeout=15,
            ) as response:
                response.raise_for_status()

                content_type = response.headers.get("Content-Type", "")
                if content_type.startswith("application/json"):
                    self.log_message(response.json()["update"])
                    return

                with NamedTemporaryFile(
                    dir=update_path.parent, suffix=".part", delete=False
                ) as file:
                    temporary_path = Path(file.name)

                    for chunk in response.iter_content(chunk_size=8192):
                        if chunk:
                            file.write(chunk)

                with temporary_path.open("rb") as file:
                    signature = file.read(2)

                if signature != b"MZ":
                    raise ValueError("Serwer nie zwrócił poprawnego pliku EXE.")

                temporary_path.replace(update_path)
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)

        self.log_message(
            f"Pobrano {update_path.name}. Zamknij program i uruchom nowy.", "green"
        )


def start(argv: Sequence[str] | None = None) -> None:
    """Wybiera GUI lub CLI i obsługuje przerwanie przez użytkownika."""

    if argv is None:
        argv = sys.argv[1:]

    try:
        if argv:
            from cli import main as run_cli

            exit_code = run_cli(argv)
            raise SystemExit(exit_code)

        app = Application()
        app.run()
    except KeyboardInterrupt:
        print("Przerwano przez użytkownika.", file=sys.stderr)
        raise SystemExit(130)
