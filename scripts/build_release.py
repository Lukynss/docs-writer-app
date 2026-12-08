"""Sestaví samostatný arm64 bundle v nové složce, zachová předchozí buildy."""

import ast
import argparse
import hashlib
from importlib import metadata
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import urllib.request

ROOT = Path(__file__).resolve().parents[1]


def run(*args):
    subprocess.run(args, cwd=ROOT, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--license-cache", type=Path,
                        help="ThirdPartyLicenses z ověřeného buildu se stejným pynput")
    args = parser.parse_args()
    cached_gpl = cached_source = None
    if args.license_cache:
        cached_gpl = args.license_cache / "COPYING.GPL-3.0"
        cached_source = args.license_cache / "Sources" / f"pynput-{metadata.version('pynput')}.tar.gz"
        if not cached_gpl.is_file() or not cached_source.is_file():
            parser.error("V cache chybí GPL nebo zdroj přesné nainstalované verze pynput")
    tree = ast.parse((ROOT / "docs_writer.py").read_text(encoding="utf-8"))
    version = next(ast.literal_eval(n.value) for n in tree.body
                   if isinstance(n, ast.Assign)
                   and any(isinstance(t, ast.Name) and t.id == "APP_VERSION" for t in n.targets))
    (ROOT / "dist").mkdir(exist_ok=True)
    output = Path(tempfile.mkdtemp(prefix=f"release-{version}-", dir=ROOT / "dist"))
    log_path = output / "build.log"
    print(f"Building app; log: {log_path}", flush=True)
    with log_path.open("w") as log:
        subprocess.run([sys.executable, "setup.py", "py2app", "--arch=arm64",
                        f"--dist-dir={output}", f"--bdist-base={output / 'build'}"],
                       cwd=ROOT, check=True, stdout=log, stderr=subprocess.STDOUT)
    bundle = output / "Docs Writer.app"
    licenses = bundle / "Contents" / "Resources" / "ThirdPartyLicenses"
    licenses.mkdir()
    # Texty z přesně těch verzí knihoven, které se právě přibalily.
    for dist in metadata.distributions():
        name = dist.metadata["Name"]
        for entry in dist.files or []:
            if any(token in entry.name.lower() for token in ("license", "copying")):
                source = Path(dist.locate_file(entry))
                if source.is_file():
                    destination = licenses / f"{name}-{dist.version}" / str(entry)
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, destination)
    py_ver = f"python{sys.version_info.major}.{sys.version_info.minor}"
    for source in (Path(sys.base_prefix) / f"lib/{py_ver}/LICENSE.txt",
                   Path(sys.base_prefix) / "lib/tk8.6/demos/license.terms"):
        if source.exists():
            shutil.copy2(source, licenses / f"Python-Tk-{source.name}")
    shutil.copy2(ROOT / "DISTRIBUTION.md", licenses / "DISTRIBUTION.md")
    # LGPL v3 odkazuje také na GPL v3; distribuovat oba úplné texty.
    if cached_gpl:
        shutil.copy2(cached_gpl, licenses / "COPYING.GPL-3.0")
    else:
        with urllib.request.urlopen("https://www.gnu.org/licenses/gpl-3.0.txt", timeout=30) as response:
            (licenses / "COPYING.GPL-3.0").write_bytes(response.read())
    # Neupravovaný LGPL zdroj je součástí stejného archivu jako aplikace.
    sources = licenses / "Sources"
    sources.mkdir()
    if cached_source:
        shutil.copy2(cached_source, sources / cached_source.name)
    else:
        run(sys.executable, "-m", "pip", "download", "--no-deps", "--no-binary=:all:",
            "--no-build-isolation", f"pynput=={metadata.version('pynput')}", "--dest", str(sources))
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
