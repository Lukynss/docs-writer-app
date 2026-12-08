# Docs Writer

> macOS nástroj který automaticky "píše" text do jakékoliv aplikace – znak po znaku, jako by to psal člověk.

---

## Co to dělá

Vložíš text, klikneš Start, přepneš se do jiného okna (Word, Google Docs, prohlížeč…) a aplikace začne text sama psát. Simuluje lidské psaní – náhodné prodlevy, pauzy po větách, občasné zastavení jako když člověk přemýšlí, a volitelně i překlepy které si hned opraví backspacem.

---

## Požadavky

- macOS
- Python 3.12+

```bash
pip install -r requirements.txt
```

---

## Spuštění

Hotový release **v3.2.1 pro Apple Silicon (M1 a novější)** je na
[GitHub Releases](https://github.com/Lukynss/docs-writer-app/releases/latest).
Stáhni `DocsWriter.zip`, rozbal ho a přesuň aplikaci do `/Applications`.
Python je přibalený; není potřeba jej instalovat.

Toto vydání má ad-hoc podpis, zatím nemá Apple notarizaci. Pokud macOS
spuštění zablokuje, po pokusu o otevření použij **Nastavení systému →
Soukromí a zabezpečení → Přesto otevřít** pro tuto aplikaci.
Nevypínej ochranu Gatekeeper pro celý systém.

Pro spuštění ze zdrojů:

```bash
cd "Docs writer"
.venv/bin/python docs_writer.py
```

> Nespouštěj přes `setup.py` – to je jen pro build `.app` bundlu. Změny v kódu se projeví jen při spuštění `.py` souboru přímo.

---

## Jak to použít

1. Vlož nebo napiš text do textového pole
2. Klikni **Start** (nebo zmáčkni **⌃⇧V** – funguje globálně)
3. Máš **4 sekundy** na přepnutí do cílového okna
4. Aplikace začne sama psát
5. **⌃⇧V** = pauza / pokračovat, **ESC** nebo **Stop** = přerušit – obojí funguje i když je fokus v cílové aplikaci

Obě zkratky jdou změnit v sidebaru v sekci **KLÁVESOVÉ ZKRATKY** – klikni na
tlačítko u akce a stiskni novou kombinaci. Uloží se a platí hned.

---

## Nastavení stylu psaní

| Nastavení | Popis | Výchozí |
|---|---|---|
| **WPM** | Rychlost psaní ve slovech za minutu (5–480, po 1 WPM) | 180 |
| **Rozptyl úderů** | Jak nevyrovnané je tempo kláves (0 % = robot) | 45 % |
| **Pauza po větě** | Základ zastavení po `.` `,` a novém odstavci | 0.6 s |
| **Zamyšlení** | Šance na delší pauzu před slovem (0.5–1.8 s) | 6 % |
| **Překlepy** | Šance na překlep (sousední klávesa) + oprava backspacem | 2 % |
| **Revizní pauzy** | Delší přestávky (3–7 s) → historie verzí v Google Docs vypadá jako lidské psaní po částech | zapnuto, ~45 s |

Všechno jde měnit i za běhu psaní. Tlačítko **📖 Tutoriál** v sidebaru
vysvětluje k čemu co je (včetně toho, co je potřeba v macOS povolit),
**⬆ Zkontrolovat aktualizace** porovná verzi s posledním GitHub releasem
a nabídne stažení (vyžaduje nastavit `GITHUB_REPO` nahoře v
`docs_writer.py`).

V sekci **NASTAVENÍ** jde přepnout jazyk celé aplikace – čeština,
angličtina, němčina. Jazyk i vlastní zkratky se ukládají do
`~/Library/Application Support/Docs Writer/settings.json`.

---

## Jak funguje simulace psaní

| Mechanismus | Šance | Efekt |
|---|---|---|
| Základní prodleva | vždy | odvozená z WPM ± nastavitelný rozptyl |
| Pauza po větě | vždy | 0.8–2× nastavené pauzy po `.` `!` `?` |
| Pauza po čárce | vždy | 0.25–0.7× nastavené pauzy po `,` `;` `:` |
| Pauza po odstavci | vždy | 0.7–1.5× nastavené pauzy po Enteru |
| Nádech mezi slovy | 15 % | +0.1–0.35 s po mezeře |
| Rychlý výbuch | 5 % | prodleva ×0.4 (známá kombinace kláves) |
| Zamyšlení | nastavitelné | +0.5–1.8 s před slovem |
| Překlep | nastavitelné | špatný znak → pauza → backspace → správný znak |
| Revizní pauza | ~1× za interval | 2.5–7 s přestávka na hranici slova (kvůli historii verzí) |

---

## Build standalone .app

```bash
.venv/bin/python setup.py py2app
```

`.app` se objeví ve složce `dist/`. Po každé změně kódu je potřeba znovu buildovat.

Pro release včetně licencí závislostí, zdroje pynput, ZIPu a SHA-256:

```bash
.venv/bin/python -m pip install -r requirements-build.txt
.venv/bin/python scripts/build_release.py
```

Skript vytvoří novou složku `dist/release-3.2.1-…` a nepřepisuje staré buildy.
Při nedostupnosti GNU/PyPI lze přidat `--license-cache` s cestou ke složce
`ThirdPartyLicenses` z předchozího ověřeného buildu se stejnou verzí pynput.
Balíček je arm64; Intel build není v tomto vydání ověřený. Před publikací spusť
`"dist/release-3.2.1-…/Docs Writer.app/Contents/MacOS/Docs Writer" --smoke-test`.
Musí vypsat `STARTUP_OK version=3.2.1` a skončit s návratovým kódem 0.

Testy (neodesílají klávesy do jiných aplikací):

```bash
.venv/bin/python -m unittest discover -s tests -v
DOCS_WRITER_GUI_TEST=1 .venv/bin/python -m unittest discover -s tests -v
```

---

## Accessibility oprávnění

Při prvním spuštění macOS pravděpodobně zablokuje simulaci kláves. Je potřeba přidat oprávnění:

**Nastavení → Soukromí a zabezpečení → Zpřístupnění → přidej Terminal (nebo .app)**

Bez toho se okno otevře, ale žádné klávesy se neodešlou – aplikace na to
při Startu upozorní dialogem. Pro globální zkratky (⌃⇧V, ESC) může macOS
chtít i **Sledování vstupu** (Input Monitoring).

V aplikaci je aktuální stav oprávnění a tlačítko do nastavení macOS.
Povolení pro Terminal neplatí automaticky pro `.app`. Bez Sledování vstupu
zůstávají dostupná tlačítka v okně; globální zkratky se zapnou po udělení
oprávnění (macOS může vyžadovat restart aplikace).

Chyby spuštění najdeš v `~/Library/Logs/Docs Writer/startup.log`.
Podpis Apple, licence kódu a placené klíče popisuje [DISTRIBUTION.md](DISTRIBUTION.md).

## Nový vzhled (zatím nevydáno)

- Minimalistický design postavený na původním logu: tmavě modré okno v odstínu
  loga, jeho modrá jako jediný akcent a uprostřed list s ohnutým rohem jako
  papír v logu. Právě dopsaný kousek textu je modrý s kurzorem — stejně jako
  rozepsaný poslední řádek v logu. Všude systémové písmo SF.
- Zdroj a průběh jsou jeden list. Po Startu je celý text nejdřív světle
  šedý, napsaná část ztmavne a modrý kurzor jede za posledním napsaným
  znakem (v pauze a přestávce bliká). Linka nahoře na listu ukazuje průběh.
- Odpočet je kartička přímo na listu, chybějící oprávnění žlutý lístek
  (jen dokud nejsou povolená). Na prázdném listu je hlavní akcí „Vložit
  text“ a Start je ztlumený, dokud není co psát.
- Ve stavovém řádku je odhad, jak dlouho bude psaní trvat, a za běhu
  zbývající čas.
- Skupiny v bočním panelu jdou sbalit; aplikace si pamatuje, které máš
  otevřené. Historie dokumentu, zkratky a jazyk jsou ze začátku sbalené.
- Když psaní zastavíš v půlce, zbytek zůstane šedý i po změně jazyka;
  první úprava textu stav běhu vynuluje.
- Logo a ikona aplikace zůstávají původní.

## Změny ve v3.2.1

- Rychlost lze nastavit od 5 do 480 WPM po jednom WPM.
- Při 5 WPM je základní prodleva 2,4 sekundy na znak; styl psaní ji dále upravuje.
- Nativní horní pruh s názvem je sjednocený s aplikací; tlačítka macOS zůstávají.
  Okno lze přesouvat tažením za záhlaví aplikace nebo pracovní plochy.

## Změny ve v3.2.0

- Zahrnuje dosud nepublikované opravy startu na macOS 26.
- Čitelnější tmavé téma, větší text, vložení ze schránky a vymazání textu.
- Skutečný stav oprávnění, prázdný text nespustí psaní, Stop je aktivní jen při běhu.
- Události z pracovních vláken jdou přes frontu; průběh se překresluje při změně.
- Počítání znaků reaguje i na vložení a změna jazyka zachová zdroj i výstup.
- Oprava emoji, ukončení listenerů a zotavení z chyby při odesílání kláves.

> Po každém novém buildu `.app` bere macOS aplikaci jako novou – starý
> záznam v Zpřístupnění smaž tlačítkem **−** a přidej aplikaci znovu
> přes **+**.

---

## Struktura souborů

```
docs_writer.py   ← celá aplikace (UI + typing engine + logika kláves)
setup.py         ← konfigurace py2app pro build .app bundlu
requirements.txt ← Python závislosti
launcher.py     ← start bundlu a diagnostické logy
scripts/build_release.py ← sestavení, licence, ZIP a kontrolní součet
DISTRIBUTION.md ← podpis Apple, licence a postup distribuce
tests/          ← regrese enginu, vláken a GUI
CLAUDE.md        ← poznámky pro Claude Code
```

Web žije v samostatném repozitáři `Lukynss/docs-writer-web`.
