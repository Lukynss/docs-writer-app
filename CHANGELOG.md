# Docs Writer 3.3.1

- Aplikaci podepisuje Developer ID a kontroluje ji Apple. První spuštění už
  neblokuje, stačí potvrdit **Otevřít**.
- Povolení Zpřístupnění drží na podpisu, takže další aktualizace ho nemají rušit.
  Při přechodu z 3.3.0 a starších ho ještě jednou zapni. Tlačítko **Povolit**
  přitom samo odstraní záznam po staré verzi, který jen vypadal zapnutý.
- Opravený vzácný pád během psaní. Python občas uklízel paměť uprostřed volání
  z macOS a aplikace se bez varování zavřela.
- Upozornění na chybějící oprávnění se v malém okně zalomí hned po otevření.

# Docs Writer 3.3.0

## Spolehlivější psaní

- Klávesy dostává jen aplikace, ve které psaní začalo. Když přepneš jinam, psaní
  počká a po návratu naváže. Dřív se text psal do čehokoli, co bylo vpředu.
  Platí to i pro Spotlight a podobné panely, které si berou klávesnici.
- Zastavené psaní jde dokončit od přesného znaku tlačítkem **Pokračovat**.
- Nastavená rychlost odpovídá skutečnosti. Při 180 WPM se dřív psalo jen
  148 WPM, při 480 WPM 332. Odhad doby započítává i pauzy.
- Pauza a Stop reagují hned, i uprostřed dlouhé přestávky. Rozepsaný překlep se
  před zastavením smaže.
- Dlouhé texty nezasekávají okno: 200 000 znaků jde vložit i napsat.
- Během psaní se Mac neuspí a tempo se nezpomalí, ani když je okno schované.
- Text se před psaním očistí od neviditelných řídicích znaků.

## Méně oprávnění

- Stačí **Zpřístupnění**. Sledování vstupu už aplikace nepotřebuje, zkratky
  registruje přímo v macOS.
- ESC patří aplikaci jen během psaní, jinak funguje všude normálně.
- Po aktualizaci aplikace pozná, že macOS povolení zrušil, a provede tě obnovením.

## Ovládání

- Vzhled postavený na logu: tmavě modré okno, bílý list s ohnutým rohem, čerstvě
  napsaný text modře. Zdroj a průběh jsou jeden list.
- Malý panel nad dokumentem s odpočtem, průběhem, Pauzou a Stopem.
- Úvodní průvodce na prázdném listu, samostatné okno Nastavení (⌘,) a nabídky
  macOS se zkratkami ⌘N, ⌘W a ⌘Z, i pro vrácení vymazaného textu.
- Nové řádky jako ⇧↩ pro chaty, kde Enter odesílá zprávu.
- Jednou denně tichá kontrola nové verze, jde vypnout.

## Balíček

- Menší o 38 % (47 MB místo 76 MB), bez knihoven, které aplikace nepoužívá.
- Balíček už neobsahuje cesty z počítače, na kterém vznikl.
- Odstraněna závislost na pynput a s ní i povinnosti licence LGPL.

# Docs Writer 3.2.1

- Rychlost psaní nyní podporuje **5–480 WPM** po jednom WPM.
- Odstraněný samostatný nativní pruh s názvem okna; zachována macOS tlačítka
  i přesouvání okna tažením za záhlaví.
- Zaokrouhlení hodnoty posuvníku zachovává přesnou zvolenou celočíselnou rychlost.
- Výchozí rychlost zůstává 180 WPM. Při 5 WPM je základní prodleva 2,4 s na znak,
  před započtením variability a dalších pauz.

# Docs Writer 3.2.0

Toto vydání zahrnuje opravy spouštění na macOS 26, které chyběly ve veřejném
v3.1.0, a vylepšuje ovládání a stabilitu aplikace.

- Tk se inicializuje před AppKit; rozložení klávesnice se načítá na hlavním vlákně.
- Editor se otevře i bez povoleného Sledování vstupu. Stav oprávnění se skutečně
  kontroluje a tlačítko otevře odpovídající nastavení macOS.
- Čitelnější tmavé rozhraní, větší text, tlačítka Vložit text / Vymazat,
  smysluplné stavy Start a Stop, zachování textu při změně jazyka.
- Fronta událostí mezi vlákny, méně překreslování, oprava emoji a zavírání.
- Diagnostika startu v `~/Library/Logs/Docs Writer/startup.log`.
- Přibalené licence závislostí, GPL/LGPL texty a odpovídající zdroj pynput.

## Instalace

1. Stáhni **DocsWriter.zip**, rozbal jej a přesuň **Docs Writer.app** do Aplikací.
2. Balíček je pro **Apple Silicon (M1 a novější)**. Python se neinstaluje.
3. Aplikace zatím není notarizovaná Applem. Pokud macOS spuštění zablokuje,
   po pokusu o otevření použij **Nastavení systému → Soukromí a zabezpečení →
   Přesto otevřít**.
4. Povol **Docs Writer** ve **Zpřístupnění** a pro globální zkratky ve
   **Sledování vstupu**. Oprávnění udělené Terminálu neplatí pro `.app`.
   Pokud starý záznam po aktualizaci nefunguje, odeber jej a přidej aplikaci znovu.

Ověřeno na macOS 26.6.2 / Apple M1: osm regresních testů včetně GUI a
spuštění samostatné aplikace po rozbalení ZIPu mimo projekt. Odesílání
kláves je v automatických testech simulované. SHA-256 je v `SHA256SUMS.txt`.

Podpis Developer ID, notarizaci a volbu licence popisuje
[DISTRIBUTION.md](https://github.com/Lukynss/docs-writer-app/blob/v3.2.0/DISTRIBUTION.md).
