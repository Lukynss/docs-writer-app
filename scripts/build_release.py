"""Sestaví samostatný arm64 bundle v nové složce, zachová předchozí buildy.

Bez parametrů vznikne balíček s ad-hoc podpisem. S `--notarize` se podepíše
certifikátem Developer ID Application, pošle Applu a dostane jeho potvrzení.
"""

import argparse
import ast
import compileall
from concurrent.futures import ThreadPoolExecutor
import hashlib
from importlib import metadata
import json
from pathlib import Path
import plistlib
import py_compile
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def run(*args):
    subprocess.run(args, cwd=ROOT, check=True)


def app_version() -> str:
    tree = ast.parse((ROOT / "docs_writer.py").read_text(encoding="utf-8"))
    return next(ast.literal_eval(n.value) for n in tree.body
                if isinstance(n, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == "APP_VERSION" for t in n.targets))


def bundled_modules(library: Path) -> set[str]:
    """Jména modulů nejvyšší úrovně, které py2app opravdu přibalil."""
    names = {p.name.split(".")[0] for folder in (library, library / "lib-dynload")
             if folder.is_dir() for p in folder.iterdir()}
    for archive in library.parent.glob("python*.zip"):
        with zipfile.ZipFile(archive) as z:
            names |= {name.split("/")[0].split(".")[0] for name in z.namelist()}
    return names


def copy_licenses(target: Path, modules: set[str]):
    """Licenční texty přesně těch knihoven, které jsou v bundlu."""
    target.mkdir()
    for dist in metadata.distributions():
        files = dist.files or []
        top = {f.parts[0].split(".")[0] for f in files
               if not f.parts[0].endswith((".dist-info", ".data")) and f.parts[0] != ".."}
        if not top & modules:
            continue
        name = f"{dist.metadata['Name']}-{dist.version}"
        found = [f for f in files if any(token in f.name.lower() for token in ("license", "copying"))
                 and Path(dist.locate_file(f)).is_file()]
        if not found:      # aspoň prohlášení autora (PyObjC má text MIT u sesterských balíčků)
            found = [f for f in files if f.name == "METADATA"]
            if "License" not in dist.metadata and "License-Expression" not in dist.metadata:
                raise SystemExit(f"Knihovna {name} neuvádí licenci, doplň ji ručně")
        for entry in found:
            destination = target / name / str(entry)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(dist.locate_file(entry), destination)
        print(f"  licence: {name}")
    lib = Path(sys.base_prefix) / "lib"
    for source in (lib / f"python{sys.version_info.major}.{sys.version_info.minor}/LICENSE.txt",
                   lib / "tk8.6/demos/license.terms"):
        if source.exists():
            shutil.copy2(source, target / f"Python-Tk-{source.name}")
    shutil.copy2(ROOT / "DISTRIBUTION.md", target / "DISTRIBUTION.md")


def remove_local_paths(bundle: Path, library: Path):
    """Bundle nesmí nést cesty (a uživatelské jméno) počítače, kde vznikl."""
    info_path = bundle / "Contents" / "Info.plist"
    info = plistlib.loads(info_path.read_bytes())
    info.get("PythonInfoDict", {}).pop("PythonExecutable", None)
    info_path.write_bytes(plistlib.dumps(info))
    # Přeložené moduly znovu přeložit s relativní cestou. Hash místo času:
    # po rozbalení ZIPu by jinak Python překládal při každém startu znovu.
    for package in (p for p in library.iterdir() if p.is_dir() and p.name != "lib-dynload"):
        for cache in package.rglob("__pycache__"):
            shutil.rmtree(cache)
        compileall.compile_dir(package, quiet=1, force=True, stripdir=str(library),
                               invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
    for cache in (bundle / "Contents" / "Resources").glob("__pycache__"):
        shutil.rmtree(cache)
    home = str(Path.home()).encode()
    leaks = [p for p in bundle.rglob("*") if p.is_file() and home in p.read_bytes()]
    for archive in library.parent.glob("python*.zip"):
        with zipfile.ZipFile(archive) as z:
            leaks += [Path(archive.name) / n for n in z.namelist() if home in z.read(n)]
    if leaks:
        raise SystemExit("V bundlu zůstaly místní cesty: "
                         + ", ".join(str(p) for p in leaks[:5]))


MACH_O = (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe")


def binaries(bundle: Path) -> list[Path]:
    """Všechny binárky v bundlu, nejvnitřnější napřed."""
    found = []
    for path in bundle.rglob("*"):
        if path.is_file() and not path.is_symlink():
            with path.open("rb") as f:
                if f.read(4) in MACH_O:
                    found.append(path)
    return sorted(found, key=lambda p: (-len(p.parts), str(p)))


def find_identity(name: str) -> str:
    """Otisk platného podpisového certifikátu, jehož jméno začíná `name`."""
    listed = subprocess.run(["security", "find-identity", "-v", "-p", "codesigning"],
                            check=True, capture_output=True, text=True).stdout
    prints = {line.split()[1] for line in listed.splitlines() if f'"{name}' in line}
    if len(prints) != 1:
        raise SystemExit(f"Certifikátů „{name}“ je v Klíčence {len(prints)}, potřebuju právě jeden. "
                         "Postup je v DISTRIBUTION.md.")
    return prints.pop()


def sign(bundle: Path, identity: str):
    """Podepíše každou binárku zvlášť, s Hardened Runtime a časovým razítkem.
    Žádné entitlements: zpětná volání ctypes i PyObjC běží i bez nich (změřeno)."""
    base = ["codesign", "--force", "--sign", identity, "--timestamp", "--options", "runtime"]
    executables = bundle / "Contents" / "MacOS"
    main_program = executables / bundle.stem
    frameworks = sorted((bundle / "Contents" / "Frameworks").glob("*.framework"))
    libraries = [p for p in binaries(bundle) if p.parent != executables
                 and not any(f in p.parents for f in frameworks)]
    # Každé razítko je dotaz na server Applu, po jednom by to trvalo minuty
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda path: run(*base, str(path)), libraries))
    for framework in frameworks:
        run(*base, str(framework))
    for program in binaries(executables):
        if program != main_program:
            run(*base, str(program))
    run(*base, str(bundle))


def notarize(bundle: Path, output: Path, profile: str):
    """Pošle aplikaci Applu ke kontrole a připojí k ní jeho potvrzení."""
    upload = output / "notarization.zip"
    run("ditto", "-c", "-k", "--keepParent", str(bundle), str(upload))
    print("Čekám na kontrolu od Applu…", flush=True)
    answer = subprocess.run(
        ["xcrun", "notarytool", "submit", str(upload), "--keychain-profile", profile,
         "--wait", "--output-format", "json"], capture_output=True, text=True)
    try:
        result = json.loads(answer.stdout)
    except ValueError:
        raise SystemExit(f"Odeslání selhalo: {answer.stderr.strip() or answer.stdout.strip()}")
    if result.get("status") != "Accepted":
        subprocess.run(["xcrun", "notarytool", "log", str(result.get("id")),
                        "--keychain-profile", profile])
        raise SystemExit(f"Apple balíček nepřijal: {result.get('status')}")
    upload.unlink()
    run("xcrun", "stapler", "staple", str(bundle))
    run("spctl", "--assess", "--type", "execute", "--verbose=2", str(bundle))


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--notarize", action="store_true",
                        help="podepsat certifikátem Developer ID a nechat ověřit Applem")
    parser.add_argument("--identity", metavar="JMÉNO",
                        help="podepsat jiným certifikátem, např. „Apple Development“ na zkoušku")
    parser.add_argument("--profile", default="docs-writer-notary",
                        help="přihlášení uložené přes notarytool store-credentials")
    options = parser.parse_args()
    # Chybějící certifikát poznat hned, ne až po sestavení
    wanted = options.identity or ("Developer ID Application" if options.notarize else None)
    identity = find_identity(wanted) if wanted else None
    version = app_version()
    (ROOT / "dist").mkdir(exist_ok=True)
    output = Path(tempfile.mkdtemp(prefix=f"release-{version}-", dir=ROOT / "dist"))
    log_path = output / "build.log"
    print(f"Building app; log: {log_path}", flush=True)
    with log_path.open("w") as log:
        subprocess.run([sys.executable, "setup.py", "py2app", "--arch=arm64",
                        f"--dist-dir={output}", f"--bdist-base={output / 'build'}"],
                       cwd=ROOT, check=True, stdout=log, stderr=subprocess.STDOUT)
    bundle = output / "Docs Writer.app"
    resources = bundle / "Contents" / "Resources"
    library = resources / "lib" / f"python{sys.version_info.major}.{sys.version_info.minor}"
    copy_licenses(resources / "ThirdPartyLicenses", bundled_modules(library))
    remove_local_paths(bundle, library)
    # Změna Resources zneplatní podpis z py2app, proto podepsat až teď.
    if identity:
        sign(bundle, identity)
    else:
        run("codesign", "--force", "--sign", "-", str(bundle))
    run("codesign", "--verify", "--deep", "--strict", str(bundle))
    if options.notarize:
        notarize(bundle, output, options.profile)
    archive = output / "DocsWriter.zip"
    run("ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", str(bundle), str(archive))
    checksum = hashlib.sha256(archive.read_bytes()).hexdigest()
    (output / "SHA256SUMS.txt").write_text(f"{checksum}  DocsWriter.zip\n")
    print(f"\nRELEASE_DIR={output}", flush=True)


if __name__ == "__main__":
    main()
