# OpenATV Scraper

Aplikacja okienkowa do pobierania konfiguracji OpenATV i aktualizacji przez SSH.

## Uruchomienie

Wymagane: uv, Python 3.10 z Tkinter, Google Chrome oraz dostep do dekodera przez SSH.

```powershell
uv sync --locked
uv run main.py
```

`uv` tworzy `.venv`. Selenium Manager dobiera sterownik do zainstalowanego Chrome.
Pierwsze pobranie sterownika wymaga internetu. `uv.lock` przechowuje wersje zaleznosci.

## Tryb CLI

Bez argumentow `uv run main.py` nadal otwiera GUI. Polecenia CLI nie tworza okna Tkinter.
Uzywaja tych samych metod pobierania tokena, zapisu SSH i aktualizacji co GUI.

```powershell
uv run main.py --help
uv run main.py run --ip 192.168.100.244 --password 1234
uv run main.py check-token --ip 192.168.100.244 --password 1234
uv run main.py write-token --ip 192.168.100.244 --password 1234 --file .\oscam.server
uv run main.py update
uv run main.py --version
```

Polecenia `run`, `check-token` i `write-token` wymagaja obu argumentow:
`--ip` oraz `--password`. Brak ktoregokolwiek konczy polecenie kodem 2,
przed utworzeniem aplikacji i polaczeniem z dekoderem. `update` nie wymaga danych SSH.
Odczyt `check-token` wyswietla konfiguracje wraz z danymi logowania czytnikow.
`write-token` sprawdza plik UTF-8 (takze z BOM) przed polaczeniem z dekoderem,
zachowuje kopie `.bak`, sprawdza zapis i restartuje softcam.

Polecenie `run` otwiera Chrome, aby umozliwic reczna weryfikacje strony.
Opcjonalne `run --headless --ip ... --password ...` ukrywa rowniez Chrome, ale gdy strona wymaga
recznej weryfikacji, polecenie zakonczy sie przekroczeniem limitu czasu.
`check-token`, `write-token` i `update` nie uruchamiaja przegladarki.
Kody zakonczenia: 0 = sukces, 1 = blad operacji, 2 = bledne argumenty, 130 = Ctrl+C.

Jesli budujesz EXE do uzywania w terminalu, buduj bez opcji `--windowed`
(np. `pyinstaller --onefile main.py`), aby bylo dostepne wyjscie terminala.

## Jak przebiega akcja

1. Aplikacja sprawdza port SSH i otwiera nowa sesje przegladarki.
2. Przed uruchomieniem skryptow skrzynki aplikacja blokuje `window.open` oraz
   nawigacje karty do innych domen. Wiadomosci w tej samej skrzynce nadal sie otwieraja.
   Skrzynka pozostaje w osobnej karcie, aby nie utracic jej adresu.
3. Formularz na `cccam.eu` korzysta obecnie z Cloudflare Turnstile. Jesli wymaga
   interakcji, wykonaj weryfikacje w widocznym oknie Chrome. Aplikacja czeka do 120 s.
4. Czeka do 120 s na wiersz wiadomosci zawierajacy `ccc` w nadawcy lub temacie,
   niezaleznie od wielkosci liter. Sprawdza aktualizowana przez strone liste bez
   przeladowywania calej karty; uwzglednia takze mail juz obecny po powrocie z formularza.
   Wybiera widoczne linki z `data-mail-id` w domenie skrzynki. Klasa `nu-reward`
   wystepuje takze przy prawdziwych mailach, wiec nie sluzy do odrzucania wiadomosci.
5. Klika link pasujacej wiadomosci. W tresci maila szuka bloku `<pre>` z sekcjami
   `[reader]` (`oscam.server`), pomijajac blok `CCcam.cfg` i tekst poza konfiguracja.
   Obsluguje tez wiadomosci w iframe oraz starsza tresc bez `<pre>`.
   Sprawdza wymagane pola konfiguracji. Jesli mail
   nie ma tokena, wraca do skrzynki i szuka kolejnego pasujacego maila w tym samym limicie czasu.
6. Wybiera plik wedlug profilu wskazanego przez `/etc/init.d/softcam`.
   Na obecnym dekoderze jest to `/etc/tuxbox/config/oscam-cccam-trial/oscam.server`.
   Starsze instalacje bez dowiazania softcam uzywaja domyslnej sciezki z kodu.
7. Wysyla token do pliku tymczasowego, zachowuje uprawnienia, tworzy kopie `.bak`
   poprzedniej konfiguracji i podmienia plik. Odczytuje go ponownie i porownuje
   z tokenem; dopiero po poprawnej weryfikacji restartuje softcam.

Po kliknieciu `Uruchom aplikacje` nie trzeba samodzielnie otwierac maila ani
kopiowac konfiguracji. Reczna interakcja moze byc potrzebna tylko do Turnstile.

Adres email i token sa zmiennymi lokalnymi pojedynczej akcji. Przegladarka jest
zamykana po sukcesie i po bledzie. Przyciski odblokowuja sie po zakonczeniu zadania.

Usunieto solver reCAPTCHA i zaleznosci audio, poniewaz aktualny formularz ich nie
uzywa. FFmpeg nie jest juz potrzebny.

## Ograniczenia zewnetrznych serwisow

Nie da sie zagwarantowac kazdego pobrania: strony moga zmienic formularze,
przekierowywac na reklamy, wymagac weryfikacji albo ograniczac liczbe skrzynek
lub aktywnych okresow testowych. Aplikacja wykrywa bledy i ma limity czasu;
nie wysyla ponownie formularza automatycznie po niejednoznacznym wyniku.

W odczycie rzeczywistej strony 2026-11-08 potwierdzono formularz `trial-email`,
`trial-submit`, Turnstile i komunikaty `trial-msg`. Po dodaniu ochrony skrzynki
2 rzeczywiste sesje Chrome pobraly adres email i pozostaly na stronie poczty,
bez reklamowych kart. Pelnego pobrania tokena i zapisu na dekoderze nie testowano.

## Serwer aktualizacji

```powershell
uv run server.py
```

Serwer nasluchuje na porcie 5000 i udostepnia `dist/main.exe`. Jesli pliku nie ma,
zwraca 404. Adres serwera i wersja aplikacji sa w `config.py`.
Pobieranie odbywa sie do pliku tymczasowego w katalogu projektu. Przerwany transfer
nie nadpisuje poprzedniego pliku EXE; plik musi miec naglowek `MZ`.

## Sprawdzenie

```powershell
uv run python -m unittest discover -s tests -v
uv run python tests/browser_smoke.py
uv run python tests/gui_smoke.py
uv pip check
```

- Testy jednostkowe: przeplyw akcji, formularz, walidacja konfiguracji,
  powrot po bledzie, przerwane pobieranie i zapis SSH z atrapami.
- Test Chrome uzywa lokalnego serwera HTTP: 4 nowe sesje, opozniony adres i mail,
  przeslany HTML skrzynki z `nu-reward`, `data-mail-id` i ukrytym szablonem,
  lista gotowa dopiero po 6,5 s bez przeladowan, klikniecie linku, wiadomosc bez tokena,
  przeslany uklad maila z `CCcam.cfg` i `oscam.server` w osobnych `<pre>`, w HTML lub iframe,
  wymuszony blad formularza oraz nastepna poprawna akcja.
- Lokalny model dekodera zastepuje transport SSH/SFTP. Prawdziwa metoda zapisu
  aplikacji wybiera aktywny profil, zapisuje pliki testowe, tworzy kopie `.bak`,
  sprawdza odczyt i wykonuje 3 restartowania modelu. Nie zapisuje na dekoderze.
- Testowana strona probuje otworzyc popup i przekierowac przez assign, replace
  i meta refresh; zadna proba nie moze dotrzec do serwera reklamy.
- Test GUI otwiera prawdziwe okno i sprawdza trzy przyciski, zadania w tle, odblokowanie po bledzie,
  zamkniecie przyciskiem X i usuniecie timerow.
- Testy nie wysylaja formularzy do zewnetrznych serwisow i nie modyfikuja dekodera.
- W odczycie rzeczywistego dekodera `192.168.100.224` potwierdzono dzialajace SSH,
  aktywny profil `oscam-cccam-trial` i istniejacy plik konfiguracji.
  Produkcyjnej konfiguracji podczas testow nie zmieniano.

## Jak czytac kod

1. `main.py` wywoluje tylko `start()`.
2. `application.start()` wybiera GUI albo CLI.
3. `cli.py`: `create_parser()` opisuje polecenia oraz wymagane dane SSH,
   `run_command()` wykonuje wybrana akcje, a `main()` obsluguje wynik i sprzatanie.
4. `ctk.py`: najpierw tworzenie widgetow, potem akcje przyciskow, kolejka logow i zamykanie.
5. `Application`: metody sa pogrupowane wedlug zadania. Glowna akcje opisuje
   `run_selenium()`, a kolejne grupy obsluguja przegladarke, poczte, token, SSH i aktualizacje.

## Pliki

- `main.py`: wywolanie funkcji `start()` z `application.py`.
- `cli.py`: argumenty i polecenia terminalowe.
- `application.py`: funkcja startowa wybierajaca GUI/CLI, obsluga Ctrl+C, przegladarka, poczta, SSH i pobieranie aktualizacji.
- `ctk.py`: okno, zadania w tle i kolejka logow.
- `config.py`: wspolna wersja i adres serwera aktualizacji.
- `server.py`: serwer udostepniajacy plik EXE.
