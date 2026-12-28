# Docs Writer

> Aplikace pro Mac, která vložený text napíše do jiné aplikace. Klávesu po klávese, tempem, které si nastavíš.

Vložíš text, klikneš na Start a pak do dokumentu (Word, Google Docs, Pages,
e-mail…). Docs Writer píše tam, kde bliká kurzor: s nestejnými prodlevami,
pauzami po větách, občasným zamyšlením a překlepy, které hned opraví.

## Instalace

Potřebuješ Mac s Apple Silicon (M1 a novější) a macOS 12 nebo novější.

1. Stáhni `DocsWriter.zip` z [posledního vydání](https://github.com/Lukynss/docs-writer-app/releases/latest),
   rozbal ho a přesuň **Docs Writer** do složky Aplikace.
2. Aplikaci otevři a potvrď **Otevřít**. Zkontroloval ji Apple, macOS se jen zeptá,
   jestli chceš spustit soubor stažený z internetu.
3. V aplikaci klikni na **Povolit** a v otevřeném seznamu zapni Docs Writer ve
   **Zpřístupnění**. Je to jediné oprávnění, které potřebuje.

## Jak to použít

1. Vlož nebo napiš text na list.
2. Klikni na **Start**, nebo zmáčkni **⌃⇧V** kdekoli v systému.
3. Během čtyř sekund klikni do dokumentu na místo, kam se má psát.
4. Průběh ukazuje malý panel nad dokumentem. Má i tlačítka Pauza a Stop, okno
   aplikace proto můžeš schovat.

| Zkratka | Co dělá |
|---|---|
| **⌃⇧V** | start, pauza a pokračování |
| **ESC** | stop; aplikace si ji bere jen během psaní, jinak funguje normálně |

Obě zkratky fungují i v ostatních aplikacích a změníš je v Nastavení (⌘,).

**Když odejdeš jinam,** psaní počká a po návratu do dokumentu naváže. Klávesy
dostává jen aplikace, ve které psaní začalo. Hlídá se celá aplikace, ne její
panely a okna, takže kurzor v ní nepřesouvej, dokud není hotovo nebo nedáš pauzu.

**Po zastavení** zůstane nenapsaný zbytek šedý. **Pokračovat** naváže přesným
znakem, **Od začátku** píše celý text znovu. Úprava textu místo zastavení zruší.

## Styl psaní

| Nastavení | Co mění | Výchozí |
|---|---|---|
| **Slov za minutu** | tempo bez pauz, 5–480 po 1 WPM | 180 |
| **Rozptyl úderů** | jak nerovnoměrné je tempo | 45 % |
| **Pauza po větě** | základ pauzy po `.` `,` a novém odstavci | 0,6 s |
| **Zamyšlení** | šance na zastavení 0,5–1,8 s před slovem | 6 % |
| **Překlepy** | šance na sousední klávesu a hned opravu | 2 % |
| **Delší přestávky** | 3–7 s mezi slovy, dokument se mezitím uloží | zapnuto, zhruba po 45 s |

Všechno jde měnit i během psaní. Odhad doby pod listem počítá i s pauzami.

V Nastavení (⌘,) jsou zkratky, panel nad dokumentem, nové řádky jako ⇧↩ (pro
chaty, kde Enter odesílá zprávu), jazyk (čeština, angličtina, němčina)
a kontrola aktualizací.

## Co se kam ukládá a posílá

- Text zůstává v počítači a po ukončení aplikace se neuloží.
- Nastavení je v `~/Library/Application Support/Docs Writer/settings.json`.
- Jednou denně se aplikace zeptá GitHubu na poslední verzi. Neposílá text ani
  nastavení a v Nastavení to jde vypnout.
- Chyby se zapisují do `~/Library/Logs/Docs Writer/startup.log`, bez textu.

## Dobrovolný příspěvek

Aplikace je zdarma a nic nezamyká. Kdo chce, může přispět na vývoj v Nastavení
nebo v nabídce **Docs Writer**. Po pátém dopsaném textu se na to jednou zeptá,
bez odpovědi ještě po třicátém. **Ne, díky** platí navždy. Počet textů zůstává
jen v nastavení na tvém Macu, tlačítko pouze otevře stránku v prohlížeči.

## Když něco nefunguje

- **Nic se nepíše.** Chybí Zpřístupnění. Aplikace to ukáže žlutým lístkem
  a tlačítkem **Povolit**.
- **Po aktualizaci přestala psát.** Verze 3.3.0 a starší měly jiný podpis, macOS
  proto povolení zruší. Klikni na **Povolit** a zapni ji v seznamu znovu. Když
  nepomůže, odeber ji tlačítkem **−** a přidej zpátky.
- **Dokument text mění.** Automatické opravy, velká písmena a závorky dělá cílová
  aplikace. Vypni je v ní.

## Spuštění ze zdrojů

Python 3.12 a novější, jen macOS:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python docs_writer.py
```

Zpřístupnění pak potřebuje aplikace, ze které skript spouštíš (např. Terminal).
Povolení pro Terminal neplatí pro `Docs Writer.app` a naopak.

### Testy

Neposílají klávesy do jiných aplikací a nemění tvoje nastavení. Testy okna se
zapínají proměnnou a okno při nich nepřebírá popředí.

```bash
.venv/bin/python -m unittest discover -s tests
DOCS_WRITER_GUI_TEST=1 .venv/bin/python -m unittest discover -s tests
```

### Sestavení

```bash
.venv/bin/python -m pip install -r requirements-build.txt
.venv/bin/python scripts/build_release.py
```

Pro vydání přidej `--notarize`, bez něj macOS aplikaci na cizím Macu zablokuje.
Vznikne nová složka `dist/release-<verze>-…` s aplikací, `DocsWriter.zip`
a `SHA256SUMS.txt`. Starší sestavení zůstanou. Balíček je jen pro arm64. Před
vydáním spusť z rozbaleného ZIPu:

```bash
"Docs Writer.app/Contents/MacOS/Docs Writer" --smoke-test
```

Musí vypsat `STARTUP_OK version=…` a skončit s kódem 0. Podpis, notarizaci
a licence popisuje [DISTRIBUTION.md](DISTRIBUTION.md), změny
[CHANGELOG.md](CHANGELOG.md).

## Soubory

```
docs_writer.py           celá aplikace: vzhled, texty, engine, okno
launcher.py              start balíčku a záznam chyb
licensing.py             vypnutý paywall (PAYMENTS.md)
setup.py                 nastavení py2app
scripts/build_release.py sestavení, licence, ZIP a kontrolní součet
tests/                   testy enginu, textu, nastavení a okna
assets/                  ikona a její generátor
```

Web je v repozitáři [Lukynss/docs-writer-web](https://github.com/Lukynss/docs-writer-web).
