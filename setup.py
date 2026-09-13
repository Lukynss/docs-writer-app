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
    "plist": {
        "CFBundleName": "Docs Writer",
        "CFBundleIdentifier": "net.svasek.docswriter",
        "CFBundleShortVersionString": VERSION,
        "CFBundleVersion": VERSION,
        "LSUIElement": False,
        "NSAppleEventsUsageDescription": (
            "Docs Writer needs accessibility access to simulate keyboard input."
        ),
    },
    "packages": ["pynput", "customtkinter"],
    "includes": ["docs_writer", "licensing", "AppKit", "ApplicationServices"],
}

setup(
    app=APP,
    name="Docs Writer",
    version=VERSION,
    options={"py2app": OPTIONS},
    setup_requires=["py2app"],
)
