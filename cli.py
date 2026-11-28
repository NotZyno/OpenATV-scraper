"""Argumenty terminala i wywołanie odpowiedniej akcji aplikacji."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from application import Application
from config import VERSION


def add_connection_arguments(parser: argparse.ArgumentParser) -> None:
    """Te same dane SSH są potrzebne w trzech poleceniach."""
    parser.add_argument("--ip", required=True, help="Adres IP lub nazwa dekodera.")
    parser.add_argument(
        "--password",
        required=True,
        help="Hasło SSH dekodera.",
    )


def create_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="OpenATV: bez argumentów otwiera GUI, z poleceniem działa w terminalu."
    )
    parser.add_argument("--version", action="version", version=VERSION)

    commands = parser.add_subparsers(dest="command", required=True)

    run_parser = commands.add_parser(
        "run", help="Pobierz token z poczty i zapisz go na dekoderze."
    )
    add_connection_arguments(run_parser)
    run_parser.add_argument(
        "--headless",
        action="store_true",
        help="Uruchom Chrome bez okna; ręczna weryfikacja strony będzie niedostępna.",
    )

    check_parser = commands.add_parser(
        "check-token", help="Wyświetl aktywną konfigurację dekodera."
    )
    add_connection_arguments(check_parser)

    write_parser = commands.add_parser(
        "write-token", help="Zapisz token z pliku na dekoderze i zrestartuj softcam."
    )
    add_connection_arguments(write_parser)
    write_parser.add_argument(
        "--file",
        type=Path,
        required=True,
        metavar="PLIK",
        help="Plik oscam.server w UTF-8.",
    )

    commands.add_parser("update", help="Pobierz aktualizację aplikacji.")

    return parser


def run_command(app: Application, args: argparse.Namespace) -> None:
    if args.command == "update":
        app.download_update()
        return

    token = ""
    if args.command == "write-token":
        # Sprawdzenie pliku odbywa się przed połączeniem SSH.
        token_text = args.file.read_text(encoding="utf-8-sig")
        token = app.validate_token(token_text)

    if args.command == "run":
        app.run_selenium(args.ip, args.password, headless=args.headless)
    elif args.command == "check-token":
        app.check_token(args.ip, args.password)
    elif args.command == "write-token":
        app.setup_ssh(token, args.ip, args.password)


def main(argv: Sequence[str] | None = None) -> int:
    parser = create_parser()
    args = parser.parse_args(argv)
    app = Application(gui=False)

    try:
        run_command(app, args)
        return 0
    except Exception as error:
        print(f"Błąd: {error}", file=sys.stderr)
        return 1
    finally:
        app.close()
