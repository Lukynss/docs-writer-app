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
