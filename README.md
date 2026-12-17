# Disk Tester Pro

Disk Tester Pro to narzędzie konsolowe dla Windows do zapisu i odczytu wzorców danych na wybranym woluminie. Porównuje zapisane bajty, pokazuje transfer i zapisuje raport w formatach TXT oraz JSON. Może pomóc wykryć błędy zapisu/odczytu i niektóre przypadki nośników z fałszywie zgłaszaną pojemnością.

> **Uwaga:** test zapisuje dane na wskazanym woluminie i może wykorzystać dużą część wolnego miejsca. Wybierz właściwy dysk, zamknij programy używające nośnika i wykonuj test tylko na nośnikach, do których masz dostęp. Dla dysków SSD i kart flash długie, pełne testy oznaczają dodatkowe zapisy.

## Możliwości

- lista dostępnych woluminów, wolnego miejsca i podstawowych informacji sprzętowych;
- tryb interaktywny oraz uruchamianie z parametrami wiersza poleceń;
- zapis pseudolosowego wzorca w blokach i weryfikacja odczytanych danych;
- statystyki zapisu i odczytu oraz raport TXT/JSON;
- opcjonalne pozostawienie plików wzorca po zakończeniu.

Informacje o modelu i numerze seryjnym pochodzą z Windows/WMI i mogą być niedostępne dla części kontrolerów. Program nie jest certyfikowanym narzędziem do oceny nośników i nie zastępuje kopii zapasowej.

## Wymagania

- Windows 10/11;
- Python 3.10 lub nowszy;
- biblioteki z `requirements.txt`;
- WMI jest opcjonalne i służy wyłącznie do odczytu informacji o sprzęcie.

## Instalacja

W PowerShellu, w katalogu projektu:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

Jeśli PowerShell nie pozwala aktywować środowiska, możesz używać interpretera bez aktywacji:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe .\disk_tester.py
```

## Uruchamianie testu dysku

Tryb interaktywny:

```powershell
python .\disk_tester.py
```

Wybierz wolumin i rozmiar testu w menu. Dostępne są szybki test 1 GB, test 4 GB oraz test własnego rozmiaru lub dostępnego wolnego miejsca.

Przykłady CLI:

```powershell
# Test 2 GB na woluminie D:
python .\disk_tester.py --target D:\ --size 2GB

# Test całego dostępnego miejsca z marginesem bezpieczeństwa
python .\disk_tester.py --target E:\ --size full

# Zapis raportów we wskazanym katalogu
python .\disk_tester.py --target E:\ --size 4GB --report-dir C:\Raporty

# Zachowanie plików testowych po weryfikacji
python .\disk_tester.py --target E:\ --size 500MB --keep-files
```

Rozmiar można podawać w bajtach lub jednostkach `KB`, `MB`, `GB` i `TB`, np. `500MB`, `8GB`. Opcja `full` zostawia domyślnie około 50 MB wolnego miejsca.

## Gdzie trafiają pliki

- Dane używane do testu rzeczywistego woluminu są tworzone w ukrytym katalogu `.disk_tester_cache` **na wskazanym dysku**. Jest to konieczne, aby sprawdzić zapis i odczyt właśnie tego nośnika. Po weryfikacji są usuwane, chyba że podano `--keep-files`. Jeśli proces zostanie wymuszony lub komputer wyłączy się w trakcie, katalog może pozostać — można go wtedy usunąć ręcznie po upewnieniu się, że nie trwa test.
- Raporty trafiają domyślnie do `reports/` obok programu. Własną lokalizację można wskazać przez `--report-dir`.
- Testy jednostkowe używają wyłącznie małych katalogów testowych w `.test_artifacts/` obok `test_suite.py`. Po każdej próbie katalog roboczy jest sprzątany. Testy jednostkowe nie zapisują wzorców na pendrive ani innym rzeczywistym dysku.
- Katalogi `reports/`, `.test_artifacts/`, `.disk_tester_cache/` i lokalne środowiska Pythona są wykluczone z Git.

## Uruchamianie testów jednostkowych

```powershell
python .	est_suite.py
```

Testy sprawdzają formatowanie rozmiarów, parser rozmiaru, zapis i weryfikację niewielkiego pliku w katalogu tymczasowym, symulację zawijania danych fałszywego nośnika oraz eksport raportu.

## Raporty

Każda pełna sesja tworzy pliki `raport_testu_dysku_<data>.txt` i `.json`. Raport może zawierać ścieżkę woluminu, model, numer seryjny, identyfikator urządzenia i wyniki testu. Przed wysłaniem raportu innym osobom sprawdź te informacje. Pliki w `reports/` nie są śledzone przez Git.

## Interpretacja

| Wynik | Znaczenie |
|---|---|
| `OK` | Odczytane dane pasują do wzorca dla zakresu, który udało się zapisać. |
| `FAKE_DRIVE` | Wykryto wzorzec niezgodności sugerujący zawijanie adresów lub dużą liczbę błędów. |
| `CORRUPTED` | Wystąpiły błędy lub różnice w danych. |
| `CANCELLED` | Test przerwano. |

Wynik zależy m.in. od systemu plików, buforowania, mostka USB i firmware kontrolera. Nie należy traktować go jako gwarantowanego pomiaru fizycznej pojemności NAND ani dowodu, że nośnik jest bezpieczny do przechowywania jedynej kopii danych.

## Struktura

- `disk_tester.py` — interfejs CLI i przebieg sesji;
- `tester.py` — generator wzorców, zapis, odczyt i analiza;
- `disk_info.py` — informacje o woluminie i urządzeniu;
- `reporter.py` — prezentacja i eksport raportów;
- `test_suite.py` — testy jednostkowe i symulacje w `.test_artifacts/`;
- `requirements.txt` — zależności projektu.
