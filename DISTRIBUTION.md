# Distribuce, podpis a licence

## Oprávnění a první spuštění

Jde o oddělené věci. Gatekeeper kontroluje původ stažené aplikace, Zpřístupnění
dovoluje posílat klávesy do jiných aplikací. Povolení pro Terminal se na
`Docs Writer.app` nepřenáší a odstranění karantény ho neuděluje.

Jiné oprávnění aplikace nepotřebuje. Globální zkratky registruje přes Carbon
`RegisterEventHotKey`, který Sledování vstupu nevyžaduje.

**Aktualizace a ztracené povolení.** macOS váže Zpřístupnění na podpis aplikace.
Ad-hoc podpis (3.3.0 a starší) se s každým sestavením měnil, takže po aktualizaci
povolení přestalo platit, i když v seznamu zůstalo zapnuté. Aplikace si pamatuje,
pod kterou verzí povolení měla, a po kliknutí na **Povolit** svůj starý záznam
nejdřív vymaže (`tccutil reset Accessibility net.svasek.docswriter`). Developer ID
je stálá identita, povolení má proto další aktualizace přežít.

Když se aplikace neotevře, spusť ji z Terminálu, vypíše chybu:

```bash
"/Applications/Docs Writer.app/Contents/MacOS/Docs Writer"
```

Záznam chyb je v `~/Library/Logs/Docs Writer/startup.log`, pády nativního kódu
v `native-crash.log` vedle něj. Vložený text se nikam nezapisuje.

## Podpis a notarizace

Vydání pro ostatní se sestavuje jedním příkazem:

```bash
.venv/bin/python scripts/build_release.py --notarize
```

Skript podepíše každou binárku certifikátem Developer ID s Hardened Runtime
a časovým razítkem, pošle aplikaci Applu, počká na výsledek, připojí k ní jeho
potvrzení a teprve potom udělá `DocsWriter.zip` a kontrolní součet. Když Apple
balíček nepřijme, vypíše důvod a skončí chybou. Bez `--notarize` vznikne jen
balíček s ad-hoc podpisem pro vlastní zkoušení.

Notarizace je kontrola škodlivého kódu, ne schvalování jako v App Store. Aplikaci
není potřeba zakládat v App Store Connect, stačí stejné členství jako pro ostatní
aplikace. Do Mac App Store se Docs Writer nehodí, protože píše do cizích oken.

### Příprava (jen jednou)

1. **Certifikát Developer ID Application.** Xcode → Settings → Accounts → vyber
   tým → **Manage Certificates…** → **+** → **Developer ID Application**. Vytvořit
   ho může jen Account Holder, u individuálního členství jeho majitel. „Apple
   Development“ je jiný typ a pro vydání nestačí. Kontrola:

   ```bash
   security find-identity -v -p codesigning
   ```

   Certifikát si z Klíčenky exportuj i s klíčem (`.p12`) a ulož mimo repozitář.
   Bez klíče na novém Macu podepisovat nejde.
2. **Heslo pro aplikaci.** Na [account.apple.com](https://account.apple.com) →
   Přihlášení a zabezpečení → Hesla pro aplikace. Ulož ho do Klíčenky, skript si ho
   odtud vezme podle jména profilu:

   ```bash
   xcrun notarytool store-credentials docs-writer-notary --apple-id EMAIL --team-id TEAM_ID
   ```

V podpisu je vidět jméno majitele členství. Heslo ani certifikát nepatří do Gitu.
Po vypršení členství fungují už vydané verze dál, nové podepsat nejde.

### Zkouška bez notarizace

```bash
.venv/bin/python scripts/build_release.py --identity "Apple Development"
```

Podepíše stejně přísně, jen jiným certifikátem, a nic nikam neposílá. Hodí se pro
ověření, že aplikace běží s Hardened Runtime. Entitlements nepotřebuje žádné:
zpětná volání ctypes a PyObjC, sledování myši i start okna fungují bez výjimek
(ověřeno na macOS 27, arm64). Kdyby je některá budoucí knihovna potřebovala,
popisuje je [PyObjC](https://pyobjc.readthedocs.io/en/latest/notes/codesigning.html).

### Kontrola před vydáním

Rozbal hotový `DocsWriter.zip` do nové složky a spusť:

```bash
codesign --verify --deep --strict --verbose=2 "Docs Writer.app"
spctl --assess --type execute --verbose=2 "Docs Writer.app"
xcrun stapler validate "Docs Writer.app"
"Docs Writer.app/Contents/MacOS/Docs Writer" --smoke-test
```

`spctl` musí odpovědět `accepted` a `source=Notarized Developer ID`. Obsah `.app`
už potom neměň. Oprávnění Zpřístupnění notarizace neuděluje.

Návody Apple:
[Developer ID](https://developer.apple.com/developer-id/),
[certifikáty](https://developer.apple.com/help/account/certificates/create-developer-id-certificates),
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

Od verze 3.3.0 aplikace nepoužívá pynput, takže odpadly povinnosti jeho licence
LGPL (přibalovat zdroj a umožnit výměnu knihovny). Zbývající knihovny mají
permisivní licence: CustomTkinter, darkdetect, packaging a PyObjC. Balíček dál
obsahuje Python a Tcl/Tk s vlastními podmínkami.

`scripts/build_release.py` uloží do
`Docs Writer.app/Contents/Resources/ThirdPartyLicenses` texty právě těch
knihoven, které v balíčku opravdu jsou. Sestavení skončí chybou, když některá
knihovna licenci neuvádí. PyObjC v některých balíčcích text licence nepřikládá,
tam se ukládá soubor `METADATA` s jejím názvem.

Před placeným vydáním si nech ověřit úplnost oznámení i pro nativní knihovny
vložené Pythonem. Tento dokument je technický přehled, ne právní posudek.

Primární zdroj:
[licence na GitHubu](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/licensing-a-repository).

## Placené klíče

Paywall je stále vypnutý (`LICENSING_ENABLED = False`). Postup integrace
Gumroadu je v [PAYMENTS.md](PAYMENTS.md). Než jej zapneš, doplň skutečný
produkt, ověř testovací nákup, refundaci, offline režim a podmínky prodeje.
Aktivační klíče samy neřeší podpis macOS ani licenci zdrojového kódu.
