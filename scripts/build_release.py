"""Sestaví samostatný arm64 bundle v nové složce, zachová předchozí buildy."""

import argparse
import ast
import compileall
import hashlib
from importlib import metadata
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


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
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
    # Změna Resources zneplatní podpis z py2app; znovu ad-hoc podepsat vnější bundle.
    run("codesign", "--force", "--sign", "-", str(bundle))
    run("codesign", "--verify", "--deep", "--strict", str(bundle))
    archive = output / "DocsWriter.zip"
    run("ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", str(bundle), str(archive))
    checksum = hashlib.sha256(archive.read_bytes()).hexdigest()
    (output / "SHA256SUMS.txt").write_text(f"{checksum}  DocsWriter.zip\n")
    print(f"\nRELEASE_DIR={output}", flush=True)


if __name__ == "__main__":
    main()
