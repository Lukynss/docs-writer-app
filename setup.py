from setuptools import setup
import ast
from pathlib import Path

APP = ["launcher.py"]

# Verze se čte bez importu GUI a nativních knihoven během buildu.
tree = ast.parse(Path("docs_writer.py").read_text(encoding="utf-8"))
VERSION = next(ast.literal_eval(node.value) for node in tree.body
               if isinstance(node, ast.Assign)
               and any(isinstance(t, ast.Name) and t.id == "APP_VERSION"
                       for t in node.targets))

OPTIONS = {
    "argv_emulation": False,
    "iconfile": "assets/icon.icns",
    "resources": ["assets/icon_1024.png", "assets/icon.icns"],
    "plist": {
        "CFBundleName": "Docs Writer",
        "CFBundleIdentifier": "net.svasek.docswriter",
        "CFBundleShortVersionString": VERSION,
        "CFBundleVersion": VERSION,
        "CFBundleDevelopmentRegion": "en",
        "CFBundleLocalizations": ["en", "cs", "de"],   # jazyk systémových dialogů
        "LSApplicationCategoryType": "public.app-category.productivity",
        # Knihovny v bundlu jsou přeložené pro 11.0; starší macOS to ohlásí sám
        "LSMinimumSystemVersion": "11.0",
        "NSHumanReadableCopyright": "© 2026 Lukáš Svašek",
        "NSAppleScriptEnabled": False,
    },
    "packages": ["customtkinter", "darkdetect"],
    "includes": ["docs_writer", "licensing", "AppKit", "ApplicationServices", "Quartz", "packaging"],
    # Co aplikace za běhu nepoužije: nástroje buildu a obrázky pro CTkImage
    "excludes": ["PIL", "pynput", "six", "setuptools", "pkg_resources", "_distutils_hack",
                 "pip", "wheel", "py2app", "numpy", "unittest", "pydoc", "pydoc_data",
                 "sqlite3", "lib2to3", "turtle", "turtledemo", "idlelib"],
}

setup(
    app=APP,
    name="Docs Writer",
    version=VERSION,
    options={"py2app": OPTIONS},
    setup_requires=["py2app"],
)
