# OpenATV Scraper

Aplikacja dla Windows do pobierania konfiguracji OpenATV i jej aktualizacji na dekoderze przez SSH. Działa jako GUI lub z poziomu CLI.

## Jak działa

1. Aplikacja uruchamia przeglądarkę i pobiera konfigurację. Jeśli strona wymaga weryfikacji, wykonujesz ją ręcznie — aplikacja jej nie omija.
2. Łączy się z dekoderem przez SSH, zapisuje kopię zapasową konfiguracji, wgrywa zmiany i sprawdza zapis.
3. Po poprawnym zapisie restartuje softcam. Dostępne jest też sprawdzanie konfiguracji, wgrywanie jej z pliku i aktualizacja aplikacji.

## Uruchomienie

Wymagania: Python 3.10–3.12, `uv`, Google Chrome oraz dostęp SSH do dekodera.

```powershell
uv sync --locked
uv run main.py
```

Bez argumentów uruchamia się GUI. Dostępne polecenia CLI i ich parametry wyświetla:

```powershell
uv run main.py --help
```

Weryfikacja stron i działanie usług zewnętrznych mogą wymagać ręcznej interakcji i nie są gwarantowane.
