# Moodle PDF downloader

Skrypt `tools/download_moodle_pdfs.py` pobiera PDF-y z kursu Moodle oraz linkowanych z niego aktywności/podstron.

## Użycie

1. Zaloguj się w przeglądarce do `https://kampus.umcs.pl`.
2. Wyeksportuj cookies dla domeny `kampus.umcs.pl` do pliku w formacie Netscape/curl, np. `cookies.txt`, albo zapisz surowy nagłówek `Cookie` do `cookie-header.txt`.
3. Uruchom:

```bash
python3 tools/download_moodle_pdfs.py --cookie-file cookies.txt
```

Albo dla pliku z nagłówkiem:

```bash
python3 tools/download_moodle_pdfs.py --cookie-header-file cookie-header.txt
```

PDF-y trafią do `moodle_pdfs/`, a lista pobranych plików do `moodle_pdfs/manifest.json`.

Domyślny kurs:

```text
https://kampus.umcs.pl/course/view.php?id=35012
```

Przed właściwym pobieraniem możesz sprawdzić, co skrypt znajdzie:

```bash
python3 tools/download_moodle_pdfs.py --cookie-file cookies.txt --dry-run
```
