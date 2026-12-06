"""Opcjonalny test rzeczywistego GUI: uv run python tests/gui_smoke.py."""

import os
import sys
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from threading import Event, Thread

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import application  # noqa: E402


def main():
    finished = Event()

    def watchdog():
        if not finished.wait(15):
            print("GUI test timed out", flush=True)
            os._exit(2)

    Thread(target=watchdog, daemon=True).start()
    app = application.Application()
    window = app.window
    errors = []
    checks = []

    def callback_error(kind, error, traceback):
        errors.append(error)
        app.close()

    window.report_callback_exception = callback_error

    def wait_for_action(next_step):
        if window.busy:
            window.after(20, lambda: wait_for_action(next_step))
        else:
            next_step()

    def wait_for_log(text, next_step):
        if text in window.log_textbox.get("1.0", "end"):
            next_step()
        else:
            window.after(20, lambda: wait_for_log(text, next_step))

    def fail(ip, password):
        raise RuntimeError("controlled failure")

    def succeed():
        window.log_message("Worker log", "green")

    def check_token(ip, password):
        window.log_message("Token checked", "green")

    window.download_token_action = fail
    window.download_update_action = succeed
    window.check_token_action = check_token

    def check_token_result():
        assert "Token checked" in window.log_textbox.get("1.0", "end")
        assert all(button.cget("state") == "normal" for button in window.buttons)
        checks.append("token check")
        window.tk.call(window.protocol("WM_DELETE_WINDOW"))

    def check_success():
        assert not window.busy
        assert "Worker log" in window.log_textbox.get("1.0", "end")
        assert all(button.cget("state") == "normal" for button in window.buttons)
        checks.append("next action")
        window.buttons[2].invoke()
        window.after(20, lambda: wait_for_action(check_token_result))

    def check_error():
        assert "controlled failure" in window.log_textbox.get("1.0", "end")
        assert all(button.cget("state") == "normal" for button in window.buttons)
        checks.append("error recovery")
        window.buttons[1].invoke()
        window.after(20, lambda: wait_for_action(check_success))

    def check_missing_ip():
        assert not window.busy
        window.ip_entry.insert(0, "192.0.2.1")
        window.buttons[0].invoke()
        window.after(
            20,
            lambda: wait_for_log("Podaj hasło SSH dekodera.", check_missing_password),
        )

    def check_missing_password():
        assert not window.busy
        window.password_entry.insert(0, "test-password")
        window.buttons[0].invoke()
        window.after(20, lambda: wait_for_action(check_error))

    def start():
        assert window.ip_entry.get() == ""
        assert window.password_entry.get() == ""
        window.buttons[0].invoke()
        window.after(
            20,
            lambda: wait_for_log("Podaj adres IP dekodera.", check_missing_ip),
        )

    window.after(50, start)
    try:
        app.run()
        if errors:
            raise errors[0]
        assert checks == ["error recovery", "next action", "token check"]
        assert window.closed and app.closing
        assert not window.tk.call("after", "info")
        window.log_message("late worker message")
        window.destroy()
        interrupted = application.Application()

        def interrupt() -> None:
            raise KeyboardInterrupt

        interrupted.window.after(50, interrupt)
        stderr = StringIO()
        with redirect_stderr(stderr):
            interrupted.run()
        assert interrupted.closing and interrupted.window.closed
        assert not interrupted.window.tk.call("after", "info")
        assert stderr.getvalue() == "", stderr.getvalue()
        print(
            "GUI OK: all 3 buttons, recovery after failure, next action, X shutdown, "
            "KeyboardInterrupt in callback without traceback and timer cleanup"
        )
    finally:
        finished.set()


if __name__ == "__main__":
    main()
