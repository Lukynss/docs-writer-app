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
| **WPM** | Rychlost psaní ve slovech za minutu (60–480) | 180 |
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

---

## Accessibility oprávnění

Při prvním spuštění macOS pravděpodobně zablokuje simulaci kláves. Je potřeba přidat oprávnění:

**Nastavení → Soukromí a zabezpečení → Zpřístupnění → přidej Terminal (nebo .app)**

Bez toho se okno otevře, ale žádné klávesy se neodešlou – aplikace na to
při Startu upozorní dialogem. Pro globální zkratky (⌃⇧V, ESC) může macOS
chtít i **Sledování vstupu** (Input Monitoring).

> Po každém novém buildu `.app` bere macOS aplikaci jako novou – starý
> záznam v Zpřístupnění smaž tlačítkem **−** a přidej aplikaci znovu
> přes **+**.

---

## Struktura souborů

```
docs_writer.py   ← celá aplikace (UI + typing engine + logika kláves)
setup.py         ← konfigurace py2app pro build .app bundlu
requirements.txt ← Python závislosti
docs/index.html  ← web / landing page (GitHub Pages)
docs/SETUP.md    ← návod: publikace webu, release, paywall
CLAUDE.md        ← poznámky pro Claude Code
```