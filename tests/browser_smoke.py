"""Pelny przeplyw w Chrome z lokalna poczta i lokalnym modelem dekodera.

Uruchom: uv run python tests/browser_smoke.py
Nie wysyla formularzy do zewnetrznych serwisow i nie zmienia dekodera.
"""

import json
import re
import shlex
import shutil
import sys
import time
from contextlib import nullcontext
from html import unescape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory, gettempdir
from threading import Thread
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import application  # noqa: E402


FIXTURES = Path(__file__).with_name("fixtures")
INBOX_HTML = (FIXTURES / "inbox.html").read_text(encoding="utf-8")
MESSAGE_HTML = (FIXTURES / "message.html").read_text(encoding="utf-8")
EXPECTED_TOKEN = (
    unescape(re.findall(r"<pre[^>]*>(.*?)</pre>", MESSAGE_HTML, re.S)[1]) + "\n"
)


class Decoder:
    """Zastepuje transport SSH/SFTP, zachowujac prawdziwa logike zapisu aplikacji."""

    CONFIG = "/etc/tuxbox/config/oscam-cccam-trial/oscam.server"

    def __init__(self, root):
        self.root = root.resolve()
        self.restarts = 0
        self.path(self.CONFIG).parent.mkdir(parents=True)
        self.path(self.CONFIG).write_bytes(b"previous configuration\n")

    def path(self, remote):
        path = self.root.joinpath(*PurePosixPath(remote).parts[1:]).resolve()
        if not path.is_relative_to(self.root):
            raise ValueError("Path outside test decoder")
        return path

    def open_sftp(self):
        return nullcontext(self)

    def readlink(self, path):
        assert path == "/etc/init.d/softcam"
        return "/etc/init.d/softcam.oscam-cccam-trial"

    def stat(self, path):
        return self.path(path).stat()

    def open(self, path, mode):
        if mode == "r":
            return self.path(path).open("rb")
        return self.path(path).open(mode, encoding="utf-8", newline="")

    def chmod(self, path, mode):
        self.path(path).chmod(mode)

    def remove(self, path):
        self.path(path).unlink()

    def exec_command(self, command, timeout):
        if command == application.Application.RESTART_SOFTCAM_COMMAND:
            self.restarts += 1
        else:
            parts = shlex.split(command)
            assert parts[:2] == ["cp", "-p"] and parts[4:7] == ["&&", "mv", "-f"]
            assert parts[9:] == ["&&", "sync"]
            shutil.copy2(self.path(parts[2]), self.path(parts[3]))
            self.path(parts[7]).replace(self.path(parts[8]))
        stdout = BytesIO(b"OK")
        stdout.channel = SimpleNamespace(recv_exit_status=lambda: 0)
        return BytesIO(), stdout, BytesIO()


class Pages(BaseHTTPRequestHandler):
    sessions = 0
    requests = []
    delivery_times = {}
    message_views = []
    fail_next = False
    ad_visits = 0
    inbox_visits = []

    def log_message(self, *args):
        pass

    def handle(self):
        try:
            super().handle()
        except ConnectionResetError:
            pass

    def reply(self, body, content_type="text/html; charset=utf-8"):
        data = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    @staticmethod
    def message_body(session):
        return (
            "<div class='inbox-data-content'>"
            + MESSAGE_HTML.replace("fixture-user", f"user-{session}")
            + "<div>outside_pre=must-not-reach-decoder</div></div>"
        )

    @staticmethod
    def click_guard():
        return """<script>
            if (sessionStorage.getItem('opened-mail') !== location.href) {
                document.body.textContent = 'Open the message by clicking its inbox link.';
            }
        </script>"""

    def do_GET(self):
        path = urlsplit(self.path)
        if path.path == "/mail":
            Pages.sessions += 1 if "session" not in parse_qs(path.query) else 0
            session = parse_qs(path.query).get("session", [str(Pages.sessions)])[0]
            Pages.inbox_visits.append(session)
            self.reply(
                """<html><head><style>.hide { display: none; }</style></head><body>
                <input id="mail" value="Loading...">
                <div class="inbox-dataList">
                    <a class="viewLink nu-reward" href="/advertisement">CCC advertisement</a>
                    <ul><li><a href="/message?session=@SID@&kind=old">Welcome</a></li></ul>
                </div>
                <script>
                history.replaceState(null, '', '/mail?session=@SID@');
                const advertisement = location.href.replace('127.0.0.1', 'localhost').replace('/mail', '/advertisement');
                setTimeout(() => {
                    window.open(advertisement, '_blank');
                    location.assign(advertisement);
                    location.replace(advertisement);
                    const redirect = document.createElement('meta');
                    redirect.httpEquiv = 'refresh';
                    redirect.content = '0;url=' + advertisement;
                    document.head.append(redirect);
                }, 50);
                setTimeout(() => document.getElementById('mail').value='user-@SID@@example.test', 150);
                async function refreshInbox() {
                    const response = await fetch('/inbox?session=@SID@');
                    const links = await response.json();
                    document.querySelector('.inbox-dataList').innerHTML =
                        '<a class="viewLink nu-reward" href="/advertisement">CCC advertisement</a><ul>' +
                        links.map(url => {
                            const kind = new URL(url, location.href).searchParams.get('kind');
                            if (kind === 'reader') {
                                const html = @INBOX_HTML@.replaceAll('__MESSAGE_URL__', url);
                                const document = new DOMParser().parseFromString(html, 'text/html');
                                return document.querySelector('ul').innerHTML;
                            }
                            const sender = kind === 'reader' ? 'CcCam Support' :
                                kind === 'noise' && '@SID@' === '2' ? 'CCC notice' : 'Newsletter';
                            return '<li><span class="sender">' + sender + '</span>' +
                                '<a data-mail-id="' + kind + '" class="viewLink nu-reward" href="' + url + '">Configuration</a></li>';
                        }).join('') + '</ul>';
                }
                document.addEventListener('click', event => {
                    const link = event.target.closest('a[data-mail-id]');
                    if (link) sessionStorage.setItem('opened-mail', link.href);
                });
                // A full page refresh every 5 seconds prevents session 1 from loading.
                setTimeout(() => {
                    refreshInbox();
                    setInterval(refreshInbox, 200);
                }, '@SID@' === '1' ? 6500 : 200);
                </script></body></html>""".replace("@SID@", session).replace(
                    "@INBOX_HTML@", json.dumps(INBOX_HTML)
                )
            )
        elif path.path == "/inbox":
            session = parse_qs(path.query)["session"][0]
            links = [f"/message?session={session}&kind=old"]
            if session in Pages.delivery_times:
                links.append(f"/message?session={session}&kind=noise")
                if time.monotonic() >= Pages.delivery_times[session]:
                    links.append(f"/message?session={session}&kind=reader")
            self.reply(json.dumps(links), "application/json")
        elif path.path == "/target":
            self.reply("""<html><body>
                <a id="wt-cli-accept-all-btn" href="#" onclick="this.remove();return false;">Accept</a>
                <form id="trial-form">
                    <input id="trial-email" name="email" type="email">
                    <input name="cf-turnstile-response" type="hidden" value="">
                    <button id="trial-submit" type="submit">Send</button>
                    <div id="trial-msg"></div>
                </form>
                <script>
                setTimeout(() => document.querySelector('[name="cf-turnstile-response"]').value='local-test', 150);
                document.getElementById('trial-form').onsubmit = async (event) => {
                    event.preventDefault();
                    const response = await fetch('/submit', {method:'POST', body:document.getElementById('trial-email').value});
                    const result = await response.json();
                    const message = document.getElementById('trial-msg');
                    message.className = 'show ' + result.status;
                    message.textContent = result.message;
                };
                </script></body></html>""")
        elif path.path == "/message":
            params = parse_qs(path.query)
            session, kind = params["session"][0], params["kind"][0]
            Pages.message_views.append((session, kind))
            if kind != "reader":
                self.reply(
                    "<div class='inbox-data-content'>Newsletter without configuration.</div>"
                )
            elif int(session) % 2 == 0:
                self.reply(
                    f"<div class='inbox-data-content'><iframe src='/message-body?session={session}'></iframe></div>"
                    + self.click_guard()
                )
            else:
                self.reply(self.message_body(session) + self.click_guard())
        elif path.path == "/message-body":
            self.reply(self.message_body(parse_qs(path.query)["session"][0]))
        elif path.path == "/advertisement":
            Pages.ad_visits += 1
            self.reply("Advertisement must not be opened")
        else:
            self.reply("Not found")

    def do_POST(self):
        email = self.rfile.read(int(self.headers["Content-Length"])).decode()
        Pages.requests.append(email)
        failed = Pages.fail_next
        Pages.fail_next = False
        if not failed:
            session = email.split("@", 1)[0].removeprefix("user-")
            Pages.delivery_times[session] = time.monotonic() + 1
        self.reply(
            json.dumps(
                {
                    "status": "err" if failed else "ok",
                    "message": "controlled failure" if failed else "Sent",
                }
            ),
            "application/json",
        )


def main():
    with TemporaryDirectory(prefix="openatv-decoder-test-") as directory:
        root = Path(directory).resolve()
        assert root.parent == Path(gettempdir()).resolve()
        decoder = Decoder(root)
        server = ThreadingHTTPServer(("127.0.0.1", 0), Pages)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_port}"
        with patch("ctk.App"):
            app = application.Application()
        app.TEMP_MAIL_URL = base + "/mail"
        app.TARGET_SITE_URL = base + "/target"
        app.WAIT_TIMEOUT = 1.5
        app.MAIL_TIMEOUT = 12
        app.VERIFICATION_TIMEOUT = 5
        create_browser = app.create_browser
        app.create_browser = lambda headless=False: create_browser(headless=True)
        app.check_ssh = lambda ip: True
        app.ssh_client = lambda ip, password: nullcontext(decoder)
        successes = 0
        try:
            for session in range(1, 5):
                Pages.fail_next = session == 3
                previous = decoder.path(decoder.CONFIG).read_bytes()
                if session == 3:
                    try:
                        app.run_selenium("192.0.2.1", "test")
                    except RuntimeError as error:
                        assert "controlled failure" in str(error), error
                    else:
                        raise AssertionError("Expected form failure")
                    assert decoder.path(decoder.CONFIG).read_bytes() == previous
                else:
                    app.run_selenium("192.0.2.1", "test")
                    token = decoder.path(decoder.CONFIG).read_text(encoding="utf-8")
                    assert token == EXPECTED_TOKEN.replace(
                        "fixture-user", f"user-{session}"
                    )
                    assert token.count("[reader]") == 2
                    assert "test=a&b%1" in token
                    assert "For your installer" not in token
                    assert "CCcam.cfg" not in token
                    assert "outside_pre" not in token
                    assert (
                        decoder.path(decoder.CONFIG + ".bak").read_bytes() == previous
                    )
                    successes += 1
                assert decoder.restarts == successes
                assert app.driver is None
                assert Pages.ad_visits == 0
                assert not list(root.rglob("*.tmp"))
                print(f"Chrome + decoder run {session}: OK", flush=True)
            assert Pages.requests == [
                f"user-{session}@example.test" for session in range(1, 5)
            ]
            assert all(kind != "old" for _, kind in Pages.message_views)
            assert sum(kind == "noise" for _, kind in Pages.message_views) == 1
            assert Pages.inbox_visits == ["1", "2", "2", "3", "4"], Pages.inbox_visits
            assert sum(kind == "reader" for _, kind in Pages.message_views) == 3
            print(
                "Integration OK: supplied inbox HTML including nu-reward and hidden template, real clicks, second pre with 2 readers only, HTML/iframe extraction, exact verified decoder write, backup and 3 restarts on a local model"
            )
        finally:
            app.close_browser()
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)


if __name__ == "__main__":
    main()
