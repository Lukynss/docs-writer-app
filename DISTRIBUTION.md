# Distribuce, podpis a licence

## Proč povolení v Terminálu nestačí

Jde o oddělené věci: Gatekeeper kontroluje původ stažené aplikace;
Zpřístupnění umožňuje odesílání kláves; Sledování vstupu umožňuje globální
zkratky. Povolení pro Terminal se automaticky nepřenáší na Docs Writer.app.
Samotné odstranění karantény neopraví chybu Pythonu nebo nativního startu.

Veřejný v3.1.0 neobsahoval lokální commity 82a1ff5, 890f6de a 81fdf72.
Nové vydání zahrnuje inicializaci Tk před AppKit i načtení rozložení klávesnice
na hlavním vlákně. Kontrola oprávnění nebrání otevření editoru; bez oprávnění
je blokováno pouze psaní / spuštění listeneru globálních zkratek.

Pokud Finder hlásí „Launch error“, spusť konkrétní binárku pro výpis chyby:

```bash
"/Applications/Docs Writer.app/Contents/MacOS/Docs Writer"
```

Od v3.2.0 je Python log v `~/Library/Logs/Docs Writer/startup.log`
a nativní diagnostika v `native-crash.log` vedle něj. Log neukládá vložený text.

## Důvěryhodné vydání pro macOS

Aktuální sestavovací skript dělá **ad-hoc podpis**. Ten zajišťuje integritu
balíčku, ale nenahrazuje identitu vývojáře ani notarizaci. Pro vydání bez
varování o neověřeném vývojáři potřebuješ:

1. Apple Developer Program (Apple uvádí 99 USD ročně nebo místní cenu).
2. Certifikát **Developer ID Application** a odpovídající privátní klíč.
   „Apple Development“ je jiný typ certifikátu a pro tento účel nestačí.
3. Podepsat všechny vložené Mach-O binárky a frameworky od nejvnitřnějších,
   potom samotnou aplikaci, se secure timestamp a Hardened Runtime.
   Entitlements musí odpovídat použitému Python runtime; neudělovat je plošně.
4. ZIP poslat přes `xcrun notarytool submit … --keychain-profile … --wait`.
5. Po přijetí připojit ticket přes `xcrun stapler staple "Docs Writer.app"`,
   ověřit `codesign --verify --deep --strict` a
   `spctl --assess --type execute --verbose=2`, a vytvořit finální ZIP znovu.

Ani notarizace nedává aplikaci automaticky oprávnění Zpřístupnění.
Přihlašovací údaje a certifikáty nepatří do Git repozitáře.

Primární návody Apple:
[členství](https://developer.apple.com/support/compare-memberships/),
[Developer ID](https://developer.apple.com/developer-id/),
[notarizace](https://developer.apple.com/documentation/security/notarizing-macos-software-before-distribution).

## Licence kódu a závislostí

Repozitář zatím nemá vlastní `LICENSE`. Veřejný GitHub repozitář sám o sobě
není open-source licence. Vyber model podle zamýšlené distribuce:

- **MIT**: ostatní mohou kód upravovat a komerčně používat, pokud zachovají
  copyright a licenci. Vhodné, pokud chceš takové použití povolit.
- **Vlastní komerční licence / EULA**: nastaví oprávnění koncového uživatele;
  musí respektovat licence přibalených knihoven. Finální znění si nech
  zkontrolovat právníkem podle svého prodejního modelu.

Tato oprava sama neuděluje novou licenci k tvému vlastnímu kódu.
MIT/EULA, podpis Apple a placený aktivační klíč jsou tři odlišné věci.

`pynput 1.8.1` používá **LGPL-3.0-or-later**. Pro distribuci nestačí jen
uvést jméno knihovny: zachovej její licenci, zpřístupni odpovídající zdroj
a umožni úpravu / nahrazení knihovny podle LGPL §4. Nezakazuj reverzní
inženýrství potřebné k ladění takových úprav. Ostatní knihovny také mají
vlastní podmínky; rozhodující jsou jejich licenční soubory.

Skript přibaluje dostupné licenční texty nainstalovaných závislostí, Pythonu
a Tk do `Docs Writer.app/Contents/Resources/ThirdPartyLicenses`, včetně
zdrojového archivu přesné verze pynput. Náš runtime workaround žije v
`docs_writer.py`; soubory pynput neupravujeme. Rebuild s upraveným pynput:
rozbal přibalený zdroj, nainstaluj jej do build venv a znovu spusť py2app.
Zdroj aplikace i konfigurace buildu jsou v GitHub tagu odpovídajícího releasu.
Pynput lze také nahradit přímo v
`Contents/Resources/lib/python3.12/pynput` kompatibilní upravenou verzí.
Po změně obsahu bundlu obnov jeho lokální ad-hoc podpis příkazem
`codesign --force --sign - "Docs Writer.app"`. Úpravy LGPL komponent
a reverzní inženýrství potřebné k jejich ladění nejsou tímto vydáním zakázány.

Před placeným vydáním ověř úplnost oznámení také pro nativní knihovny
vložené Pythonem/Pillow a zvol EULA slučitelnou s LGPL. Tento dokument
je technický přehled, nikoliv právní posudek.

Primární zdroje:
[LGPL §4](https://www.gnu.org/licenses/lgpl-3.0.html),
[GNU FAQ k distribuci LGPL knihoven](https://www.gnu.org/licenses/gpl-faq.html#LGPLStaticVsDynamic),
[licence pynput](https://github.com/moses-palmer/pynput/blob/v1.8.1/COPYING.LGPL),
[licence na GitHubu](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/licensing-a-repository).

## Placené klíče

Paywall je stále vypnutý (`LICENSING_ENABLED = False`). Postup integrace
Gumroadu je v [PAYMENTS.md](PAYMENTS.md). Než jej zapneš, doplň skutečný
produkt, ověř testovací nákup, refundaci, offline režim a podmínky prodeje.
Aktivační klíče samy neřeší podpis macOS ani licenci zdrojového kódu.
