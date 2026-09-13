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

### Když jsi Developer v kamarádově týmu

Pro lokální podepisování přes `codesign` nestačí role Developer ani certifikát
Apple Development. Developer ID Application vytváří **Account Holder**.
Cloud-managed Developer ID může používat také Admin s odpovídajícím
oprávněním, ale cloudový certifikát sám není privátní klíč v lokální Klíčence.
Pokud má kamarád individuální členství, pozvání do App Store Connect z tebe
nedělá člena jeho Apple Developer Program týmu; podpis/notarizaci pak může
provést on, nebo potřebuješ vlastní odpovídající členství.

Pro tým organizace a lokální Developer ID postup:

1. V **Xcode → Settings → Accounts** ověř, že vidíš správný tým. Account Holder
   ověří tvoje oprávnění k Certificates, Identifiers & Profiles.
2. Na svém Macu otevři **Keychain Access → Certificate Assistant → Request a
   Certificate From a Certificate Authority**, zadej údaje a zvol **Saved to disk**.
   Vznikne CSR; privátní klíč zůstane v tvojí Klíčence.
3. Kamarád jako Account Holder v **developer.apple.com/account → Certificates,
   Identifiers & Profiles → Certificates → + → Developer ID Application**
   nahraje tvůj CSR. Certifikát `.cer` stáhnete a ty jej otevřeš na stejném Macu,
   kde vznikl CSR. `.cer` se tak spojí s odpovídajícím privátním klíčem.
4. Příkaz `security find-identity -v -p codesigning` musí vypsat platnou identitu
   **Developer ID Application: JMÉNO TÝMU (TEAM_ID)**. Podpis bude identifikovat
   tento tým, ne libovolné jméno autora aplikace.

Viz [role týmů](https://developer.apple.com/help/account/access/roles) a
[vytvoření Developer ID](https://developer.apple.com/help/account/certificates/create-developer-id-certificates).

### Podpis tohoto Python bundlu a notarizace

Pracuj s kopií hotové aplikace v nové složce pro podpis. Nejdříve se podepisují
všechny vložené Mach-O knihovny (`.so`, `.dylib`), vnitřní executable
`Contents/MacOS/python`, `Python.framework`, pak hlavní `.app`. Všechny použijí
stejnou Developer ID identitu, `--timestamp` a `--options runtime`.
`--deep` je vhodné pro následné ověření; nenahrazuje podpis jednotlivých částí.

PyObjC potřebuje při Hardened Runtime výjimku pro JIT callbacky. Do souboru
`entitlements.plist` připrav:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>com.apple.security.cs.allow-jit</key><true/>
</dict></plist>
```

Entitlements patří na executable (hlavní app a přibalený python), ne na
sdílené knihovny. Po podpisu otestuj start i skutečné globální zkratky.
Pokud samotné allow-jit nestačí, PyObjC dokumentuje výjimku
allow-unsigned-executable-memory; zapínej ji až při prokázané potřebě.
Viz [PyObjC podpis](https://pyobjc.readthedocs.io/en/latest/notes/codesigning.html).

Po správném podpisu a úspěšném testu lze pokračovat příkazy níže ze složky,
která obsahuje podepsanou `Docs Writer.app`. Zástupné EMAIL a TEAM_ID nahraď
účtem, který má přístup k notarizaci příslušného týmu. Heslo pro konkrétní
aplikaci vytvoř ve svém Apple účtu; notarytool se na ně zeptá interaktivně.

```bash
security find-identity -v -p codesigning
codesign --verify --deep --strict --verbose=2 "Docs Writer.app"
"Docs Writer.app/Contents/MacOS/Docs Writer" --smoke-test

xcrun notarytool store-credentials docs-writer-notary --apple-id EMAIL --team-id TEAM_ID
ditto -c -k --keepParent "Docs Writer.app" DocsWriter-for-notarization.zip
xcrun notarytool submit DocsWriter-for-notarization.zip --keychain-profile docs-writer-notary --wait
```

Pokračuj až při **Accepted**. Při Invalid načti diagnostiku přes
`xcrun notarytool log ID_PODANI --keychain-profile docs-writer-notary` a oprav
příčinu. Při čekání zjistí stav `notarytool info ID_PODANI` se stejným profilem.

```bash
xcrun stapler staple "Docs Writer.app"
xcrun stapler validate "Docs Writer.app"
spctl --assess --type execute --verbose=2 "Docs Writer.app"
ditto -c -k --sequesterRsrc --keepParent "Docs Writer.app" DocsWriter-notarized.zip
shasum -a 256 DocsWriter-notarized.zip
```

Distribuuj až tento nový archiv a jeho nový SHA-256. Po připojení ticketu
už obsah `.app` neměň. Notarizace je kontrola softwaru Applem, není to
App Store review a nenahrazuje oprávnění Zpřístupnění / Sledování vstupu.
Tyto kroky nejsou součástí současného ad-hoc buildu a zatím nebyly provedeny.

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
