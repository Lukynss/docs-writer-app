# PAYMENTS.md — příspěvek a plán paywallu

## Dobrovolný příspěvek

Zapíná ho jediná konstanta `DONATE_URL` v `docs_writer.py`: vlož do ní adresu
stránky pro příspěvek (Ko-fi apod.). Prázdná znamená, že se nikde nenabízí a nic
se nepočítá. Na webu je to `CONFIG.donateUrl`.

- Odkaz je v Nastavení a v nabídce **Docs Writer**.
- Prosba v okně přijde po dopsaném textu číslo 5, bez odpovědi naposled po 30
  (`DONATE_AFTER`). Kterékoli tlačítko ji ukončí navždy (`donate_answered`).
- Nic neodemyká, nic neodesílá. Počet textů (`finished_texts`) je jen
  v `settings.json`, aplikace pouze otevře stránku v prohlížeči.
- Verze 3.3.1 vychází bez odkazu. Až ho doplníš, popiš příspěvek i v `README.md`
  a `CHANGELOG.md`, zatím v nich schválně není.
- Se zapnutým paywallem `DONATE_URL` vyprázdni: texty říkají, že je aplikace zdarma.

# Plán paywallu (zatím vypnuto, aplikace je zdarma)

Vše je připravené tak, aby se paywall zapnul **jedním přepínačem** —
`LICENSING_ENABLED` v `licensing.py`. Dokud je `False`, aplikace se chová
úplně stejně jako dřív (žádná síť, žádné soubory, žádné dialogy).

## Model

- **Jednorázový nákup $1.99** přes **Gumroad** (žádné předplatné).
- Gumroad hostuje zip, doručí ho po zaplacení a vygeneruje **licenční klíč**.
- Nový uživatel má **7denní trial** od prvního spuštění, pak aplikace
  požádá o klíč.

## Struktura kódu

```
licensing.py     ← veškerá logika licencí (síť, uložení, stavy)
docs_writer.py   ← jediná brána v _on_start() + aktivační okno (UI vrstva)
```

### Stavy (`licensing.get_state()` → `LicenseState`)

| status     | význam                              | psaní povoleno |
|------------|-------------------------------------|----------------|
| `disabled` | paywall vypnutý (dnešní stav)       | ✅ |
| `licensed` | uložený klíč, ověření ne starší 30 d| ✅ |
| `trial`    | běží zkušební doba (`days_left`)    | ✅ |
| `expired`  | trial vypršel / klíč nejde ověřit   | ❌ |

### Blokování / povolení — pravidla

- **Jediná brána**: `licensing.allow_typing()` na začátku
  `DocsWriterApp._on_start()`. Nikde jinde se nekontroluje — Start tlačítko
  i globální zkratka ⌃⇧V procházejí stejným místem.
- Když brána vrátí `False`, místo psaní se otevře **aktivační okno**
  (`_open_license_window()` v `docs_writer.py`): stav trialu, pole pro klíč,
  tlačítko Aktivovat a odkaz Koupit (`licensing.BUY_URL`).
- **Vláknové pravidlo** (stejné jako zbytek aplikace): `get_state()` a
  `allow_typing()` nikdy nejdou na síť — bezpečné pro UI vlákno. Síťové
  ověření (`verify_key`, `activate`) běží vždy v pracovním vlákně a výsledek
  se do UI vrací přes frontu `self._ui_queue`, kterou vybírá hlavní vlákno.
- **Offline tolerance**: klíč se přeověřuje online 1× za 14 dní
  (`refresh_in_background()` při startu aplikace); bez internetu platí
  30denní grace. Refundovaný/stornovaný klíč se při přeověření odebere.
- Uloženo v `~/Library/Application Support/Docs Writer/license.json`
  (`first_run`, `license_key`, `last_verified`).

## Postup zapnutí paywallu (checklist)

1. **Gumroad**: založit produkt „Docs Writer" ($1.99), nahrát
   `DocsWriter.zip`, v nastavení produktu zapnout **Generate license keys**,
   zkopírovat **Product ID**.
2. **`licensing.py`**: `LICENSING_ENABLED = True`, doplnit
   `GUMROAD_PRODUCT_ID` a skutečné `BUY_URL`.
3. **Web** (`docs-writer-web/index.html` → `CONFIG`): `mode: "paid"`,
   `paymentUrl` = odkaz na Gumroad produkt. Tlačítko se samo změní na
   „Buy" s cenou.
4. **Distribuce**: zip nahrávat **jen na Gumroad**; na GitHub release dát
   jen tag + changelog (kontrola aktualizací v aplikaci funguje dál,
   vede na stránku release — do popisu dát odkaz na Gumroad).
   Viz `SETUP.md` ve web repu.
5. **Verze**: zvednout `APP_VERSION` v `docs_writer.py` i verzi v `setup.py`,
   rebuild py2app.
6. **Test**: čerstvý stroj/smazaný `license.json` → trial běží → přetočit
   `first_run` dozadu → objeví se aktivační okno → koupit testovací licenci
   (Gumroad má „test purchase") → aktivace projde → refund → do 14 dnů se
   klíč sám odebere.

## Kde uvidíš platby

- **Gumroad → Sales / Analytics** — každý prodej, e-mail zákazníka, klíč.
- **Gumroad → Payouts** — výplaty na účet (týdně).
- E-mailová notifikace o každém prodeji jde na účet, pod kterým je produkt.
- Počet aktivací klíče: Gumroad ukazuje `uses` u každé licence
  (aktivace volá `increment_uses_count`).

## Poctivé upozornění

Repo `docs-writer-app` je **veřejné** — kdokoli si může kontrolu licence
z kódu vyndat a aplikaci si postavit sám. Pro $1.99 utilitu je to přijatelné
riziko (platí ten, kdo chce podpořit / nechce nic řešit). Kdyby to začalo
vadit: udělat repo privátní, nebo nechat veřejný jen web.

## Možná budoucí rozšíření (teď neřešit)

- Limit počtu zařízení (kontrola `uses` z odpovědi Gumroadu).
- Stripe + vlastní malý server na vydávání klíčů (až by Gumroad nestačil).
- Deaktivace v UI („Přenést licenci na jiný počítač" → `deactivate()`).
