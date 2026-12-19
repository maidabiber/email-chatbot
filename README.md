# Email chatbot

Cilj je postavljati pitanja o Gmail porukama i prilozima i uz svaki odgovor vidjeti izvornu poruku.

## Početna struktura

- U datoteci `app/main.py` napisat ćemo prvi program.
- U folderu `tests/` pisat ćemo testove.
- Datoteke `__init__.py` označavaju Python pakete. Zasad su prazne.
- U `.gitignore` su pravila za izostavljanje lokalnih podataka i pristupnih podataka iz Gita.

## Prva vježba

Otvori folder projekta u VS Codeu. U PowerShell terminalu pokreni:

```powershell
python -m venv .venv
```

U VS Codeu pritisni Ctrl+Shift+P, odaberi Python: Select Interpreter i izaberi Python iz foldera .venv. Za tu naredbu potrebna je Microsoftova ekstenzija Python.

Provjeri putanju do novog interpretera:

```powershell
.\.venv\Scripts\python.exe -c "import sys; print(sys.executable)"
```

Za sada nema dodatnih biblioteka. Primjere poruka kasnije ćemo čuvati u lokalnom folderu `data/`.
