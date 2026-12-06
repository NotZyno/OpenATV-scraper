"""Okno aplikacji i przekazywanie logów z wątku roboczego do GUI."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from queue import Empty, Queue
from threading import Thread
from types import TracebackType

import customtkinter


class App(customtkinter.CTk):
    def __init__(
        self,
        task: Callable[[str, str], None],
        check_token: Callable[[str, str], None],
        download_update: Callable[[], None],
        ip: str,
        password: str,
    ) -> None:
        customtkinter.set_appearance_mode("System")
        customtkinter.set_default_color_theme("dark-blue")
        super().__init__()

        self.download_token_action = task
        self.check_token_action = check_token
        self.download_update_action = download_update
        self.password = password
        self.ip = ip

        self.event_queue: Queue[tuple[str | None, str | None]] = Queue()
        self.busy = False
        self.closed = False

        self.title("")
        self.geometry("500x400")
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        self.create_log_widgets()
        self.create_settings_widgets()
        self.create_buttons()

        self.after(50, self.process_events)

    # Tworzenie okna

    def create_log_widgets(self) -> None:
        log_label = customtkinter.CTkLabel(self, text="Logi akcji:", font=("Arial", 14))
        log_label.grid(row=0, column=0, padx=10, pady=(10, 0), sticky="w")

        self.log_textbox = customtkinter.CTkTextbox(self)
        self.log_textbox.grid(row=1, column=0, padx=10, pady=10, sticky="nsew")

        for color in ("red", "green", "blue", "yellow"):
            self.log_textbox.tag_config(color, foreground=color)

        self.log_textbox.insert("0.0", "Oczekiwanie na uruchomienie akcji...\n")
        self.log_textbox.configure(state="disabled")

    def create_settings_widgets(self) -> None:
        self.theme_switch = customtkinter.CTkSwitch(
            self, text="Zmień kolor", command=self.toggle_theme
        )
        self.theme_switch.grid(row=1, column=1, padx=5, pady=(20, 10), sticky="n")

        self.ip_entry = customtkinter.CTkEntry(
            self,
            placeholder_text="IP dekodera",
            textvariable=customtkinter.StringVar(self, value=self.ip),
        )
        self.ip_entry.grid(row=3, column=1, padx=5, pady=10, sticky="n")

        self.password_entry = customtkinter.CTkEntry(
            self,
            placeholder_text="Hasło SSH",
            textvariable=customtkinter.StringVar(self, value=self.password),
            show="*",
        )
        self.password_entry.grid(row=4, column=1, padx=5, pady=(0, 10), sticky="n")

    def create_buttons(self) -> None:
        button_settings = (
            (2, "Uruchom aplikację", self.start_token_download),
            (3, "Aktualizuj aplikację", self.start_update_download),
            (4, "Sprawdź aktualny token", self.start_token_check),
        )

        self.buttons = []
        for row, text, command in button_settings:
            button = customtkinter.CTkButton(self, text=text, command=command)
            button.grid(row=row, column=0, padx=10, pady=(0, 10), sticky="nsew")
            self.buttons.append(button)

    # Akcje przycisków

    def start_token_download(self) -> None:
        self.start_action(self.download_token_action)

    def start_update_download(self) -> None:
        self.start_action(self.download_update_action, needs_credentials=False)

    def start_token_check(self) -> None:
        self.start_action(self.check_token_action)

    def start_action(
        self, task: Callable[..., None], needs_credentials: bool = True
    ) -> None:
        if self.busy or self.closed:
            return

        args: tuple[str, ...] = ()
        if needs_credentials:
            ip = self.ip_entry.get().strip()
            password = self.password_entry.get()

            if not ip:
                self.log_message("Podaj adres IP dekodera.", "red")
                return

            if not password:
                self.log_message("Podaj hasło SSH dekodera.", "red")
                return

            args = (ip, password)

        self.set_busy(True)

        worker = Thread(target=self.perform_task, args=(task, args), daemon=True)
        worker.start()

    def perform_task(self, task: Callable[..., None], args: tuple[str, ...]) -> None:
        try:
            task(*args)
            self.log_message("Akcja zakończona.")
        except Exception as error:
            self.log_message(f"Błąd: {error}", "red")
        finally:
            # None informuje główny wątek, że można odblokować przyciski.
            self.event_queue.put((None, None))

    def set_busy(self, busy: bool) -> None:
        self.busy = busy

        if busy:
            state = "disabled"
        else:
            state = "normal"

        for button in self.buttons:
            button.configure(state=state)

    # Logi: wątek roboczy zapisuje do kolejki, główny wątek zmienia widgety.

    def log_message(self, message: str, color: str | None = None) -> None:
        if not self.closed:
            self.event_queue.put((message, color))

    def process_events(self) -> None:
        if self.closed:
            return

        while True:
            try:
                message, color = self.event_queue.get_nowait()
            except Empty:
                break

            if message is None:
                self.set_busy(False)
            else:
                self.append_log(message, color)

        self.after(50, self.process_events)

    def append_log(self, message: str, color: str | None) -> None:
        timestamp = datetime.now().strftime("[%H:%M:%S]")
        text = f"{timestamp} {message}\n"

        tags = ()
        if color:
            tags = (color,)

        self.log_textbox.configure(state="normal")
        self.log_textbox.insert("end", text, tags)
        self.log_textbox.see("end")
        self.log_textbox.configure(state="disabled")

    def toggle_theme(self) -> None:
        if customtkinter.get_appearance_mode() == "Light":
            mode = "dark"
        else:
            mode = "light"

        customtkinter.set_appearance_mode(mode)

    # Zamykanie okna

    def report_callback_exception(
        self, exc: type[BaseException], val: BaseException, tb: TracebackType | None
    ) -> None:
        if issubclass(exc, KeyboardInterrupt):
            self.quit()
        else:
            super().report_callback_exception(exc, val, tb)

    def destroy(self) -> None:
        if self.closed:
            return

        self.closed = True

        # Anuluj też timery CustomTkinter, zanim znikną ich funkcje Tcl.
        for callback in self.tk.call("after", "info"):
            self.tk.call("after", "cancel", callback)

        super().destroy()
