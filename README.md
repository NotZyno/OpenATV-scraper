# OpenATV Scraper

Aplikacja dla Windows do pobierania konfiguracji OpenATV i zarządzania nią na dekoderze przez SSH. Dostępna jest jako graficzne GUI oraz CLI.

## Jak działa aplikacja

1. Akcja pobierania uruchamia Chrome i odczytuje konfigurację z usługi zewnętrznej. Jeśli strona wymaga weryfikacji, wykonuje ją użytkownik - aplikacja nie omija zabezpieczeń.
2. Aplikacja sprawdza poprawność konfiguracji, łączy się z dekoderem przez SSH i ustala aktywny profil.
3. Przed zmianą zapisuje kopię zapasową, wgrywa konfigurację i ponownie odczytuje plik, aby potwierdzić zapis. Softcam jest restartowany dopiero po poprawnej weryfikacji.
4. Po zakończeniu lub błędzie przeglądarka jest zamykana, a wynik operacji trafia do logu.

Nie można zagwarantować działania stron zewnętrznych: formularze mogą się zmieniać, wymagać ręcznej weryfikacji lub być czasowo niedostępne. Trzeba wtedy naprawić aplikację.

## GUI

Okno pozwala podać adres dekodera i hasło SSH. Dostępne są trzy akcje:

- **Uruchom aplikację** - pobiera konfigurację i zapisuje ją na dekoderze.
- **Sprawdź aktualny token** - odczytuje bieżącą konfigurację dekodera.
- **Aktualizuj aplikację** - sprawdza i pobiera nowszą wersję.

Postęp i błędy są pokazywane w logu. Zadania wykonują się w tle, a przyciski pozostają zablokowane do zakończenia aktywnej operacji. Interfejs obsługuje przełączanie jasnego i ciemnego motywu.

## CLI

Bez poleceń program uruchamia GUI. CLI wykonuje operacje bez tworzenia okna i korzysta z tej samej logiki aplikacji:

- `run` - pobranie konfiguracji i zapis przez SSH (Chrome może być widoczny; w trybie headless nie da się wykonać ręcznej weryfikacji).
- `check-token` - odczyt bieżącej konfiguracji.
- `write-token` - sprawdzenie pliku konfiguracyjnego i zapis przez SSH.
- `update` - pobranie aktualizacji; nie wymaga danych połączenia z dekoderem.

Operacje na dekoderze wymagają adresu (`--ip`) i hasła SSH (`--password`). Pełna lista opcji:

```powershell
uv run main.py --help
```

## Uruchomienie

Wymagania: Windows, Python 3.10–3.12 z Tkinter, `uv`, Google Chrome oraz dostęp SSH do dekodera.

```powershell
uv sync --locked
uv run main.py
```

`uv sync --locked` instaluje zależności zgodne z `uv.lock`. Pierwsze uruchomienie Selenium może pobrać sterownik Chrome i wymagać dostępu do internetu.

## Aktualizacje

GUI i CLI mogą pobrać aktualizację z serwera wskazanego w `config.py`. `server.py` udostępnia przygotowany plik `dist/main.exe`. Aktualizator pobiera plik tymczasowo, sprawdza go i dopiero wtedy zapisuje jako pobrany program; przerwany transfer nie nadpisuje poprzedniej kopii.

## Testy

Uruchomienie testów:

```powershell
uv run python -m unittest discover -s tests -v
uv run python tests/browser_smoke.py
uv run python tests/gui_smoke.py
uv pip check
```

Testy jednostkowe sprawdzają m.in. argumenty CLI, walidację konfiguracji, obsługę błędów oraz zapis SSH z użyciem atrap. Test przeglądarki korzysta z lokalnej strony testowej i sprawdza typowe wyniki pobierania. Test GUI weryfikuje przyciski, logi, odzyskanie po błędzie, wykonanie kolejnej akcji i zamknięcie okna. Testy nie wysyłają formularzy do usług zewnętrznych ani nie zmieniają konfiguracji rzeczywistego dekodera.

## Główne moduły

- `main.py` i `application.py` - start programu oraz wybór GUI/CLI i logika operacji.
- `ctk.py` - okno, przyciski, logi i zadania w tle.
- `cli.py` - polecenia terminalowe.
- `config.py` i `server.py` - wersja, adres aktualizacji i serwer plików.
