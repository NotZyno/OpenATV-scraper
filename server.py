from __future__ import annotations

from pathlib import Path

from flask import Flask, Response, jsonify, request, send_file

# Nie zapomnieć o pyinstaller --onefile --windowed main.py
# oraz o zmianie VERSION w config.py przy każdej aktualizacji
from config import VERSION as LATEST_VERSION
from config import PORT as SERVER_PORT

UPDATE_FILE = Path(__file__).resolve().parent / "dist" / "main.exe"


def parse_version(version: str) -> tuple[int, ...]:
    """Zamienia np. 1.10.0 na liczby (1, 10, 0), aby porównać wersje."""
    numbers = []
    for part in version.split("."):
        numbers.append(int(part))

    while len(numbers) > 1 and numbers[-1] == 0:
        numbers.pop()

    return tuple(numbers)


def create_app() -> Flask:
    app = Flask(__name__)

    @app.route("/", methods=["GET"])
    def index() -> Response | tuple[Response, int]:
        try:
            version = request.args.get("version")

            needs_update = True
            if version is not None:
                current_version = parse_version(version)
                latest_version = parse_version(LATEST_VERSION)
                needs_update = current_version < latest_version

            if needs_update:
                return send_file(UPDATE_FILE, as_attachment=True)
            return jsonify({"update": "Brak aktualizacji"})
        except ValueError:
            return jsonify({"update": "Nieprawidłowa wersja aplikacji"}), 400
        except FileNotFoundError:
            return (jsonify({"update": "Nie znaleziono pliku aktualizacji"}), 404)

    return app


def main() -> None:
    app = create_app()
    app.run("0.0.0.0", port=SERVER_PORT)


if __name__ == "__main__":
    main()
