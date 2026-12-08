# CLAUDE.md

Guidance for Claude Code when working in this repository.

## What this project is

**Docs Writer** — a macOS desktop app that "types" pasted text into any other
application (Word, Google Docs, browser…) character by character, simulating a
human typist: variable per-key delays, longer pauses after punctuation and
newlines, and occasional random "thinking" pauses mid-text.

Typical flow: paste text → Start → 4-second countdown to switch to the target
window → app types the text via synthetic keyboard events → ESC or Stop to
abort, Start button doubles as Pause/Resume while typing.

## Running

```bash
.venv/bin/python docs_writer.py
```

- Always run the `.py` file directly during development. `setup.py` is only
  the py2app config for building a standalone `.app` (`.venv/bin/python
  setup.py py2app` → output in `dist/`); code changes do NOT affect an already
  built `.app`.
- macOS only — keyboard simulation uses Quartz (`CGEventPost`), so it cannot
  run on Windows/Linux.
- Requires Accessibility permission: System Settings → Privacy & Security →
  Accessibility → allow Terminal (or the built `.app`). Without it the window
  opens but no keys are sent.

## Files

```
docs_writer.py   ← the whole app: theme constants, typing engine, UI (single file by design)
licensing.py     ← future Gumroad paywall, dormant (LICENSING_ENABLED = False)
PAYMENTS.md      ← paywall design + how to switch it on (Czech)
setup.py         ← py2app build config only
requirements.txt ← Python deps
README.md        ← user-facing docs (in Czech)
assets/          ← icon.icns (app icon used by py2app) + make_icon.py generator
```

The app is free for now. The paywall is fully wired but off: the single gate
is `licensing.allow_typing()` at the top of `DocsWriterApp._on_start()` —
while `LICENSING_ENABLED` is `False` it always returns `True` and touches
nothing (no network, no files). Everything about enabling it lives in
`PAYMENTS.md`.

The landing-page website lives in a separate repo:
[Lukynss/docs-writer-web](https://github.com/Lukynss/docs-writer-web)
(local folder `../docs-writer-web` — `index.html` + `SETUP.md`). Its
download/buy buttons are driven by the `CONFIG` object at the bottom of
`index.html` and point at this repo's GitHub releases. `GITHUB_REPO` at the
top of `docs_writer.py` powers the in-app update check.

## Architecture of docs_writer.py

Single file, three layers, top to bottom:

1. **Theme constants, settings, i18n + `_type_char()`** — palette derived
   from the original logo (`LOGO_BLUE` #4F6FFF → `LOGO_DEEP` #2A3D99): dark
   logo-blue `DESK`/`SPINE` chrome, logo blue as the only accent (`PRIMARY`
   for Start / caret / just-typed text, `LOGO_BLUE` for sliders and the
   progress line), a cool-white `PAPER` page with a folded top-right corner
   (`_page_fold`, like the paper in the logo), dark `INK` for typed text,
   grey `PENCIL` for pending text and the last `FRESH_CHARS` typed characters
   tagged `fresh` (blue, like the half-written last line in the logo).
   System font (SF) everywhere; persisted user settings (`_load_settings`/`_save_settings` →
   `~/Library/Application Support/Docs Writer/settings.json`: `language`,
   `hotkey_toggle`, `hotkey_stop`); localization (`LANGUAGES` cs/en/de,
   `STRINGS` dict, `tr(key)` — ALL UI strings go through `tr()`; switching
   language calls `_rebuild_ui()` which destroys and rebuilds every widget);
   hotkey helpers (`_valid_hotkey`, `_hotkey_label` → ⌃⇧V symbols); and the
   low-level key sender. `_type_char` posts Quartz keyboard events; `\n` and
   `\t` use hardware keycodes (36, 48), everything else goes through
   `CGEventKeyboardSetUnicodeString` so any Unicode (incl. Czech diacritics)
   works. The file also carries two macOS-26 workarounds: pynput's keyboard
   layout is read once on the main thread (`_prime_keycode_context`, TIS*
   APIs crash off-main-thread) and the Dock icon is set only after the Tk
   window exists (an early `NSApplication` breaks Tk).
2. **`TypingEngine`** — runs on a background thread (`start(text)` spawns it).
   Owns `_stop_flag` / `_pause_flag` (`threading.Event`) and exposes shared
   state the UI reads by polling: `pos`, `total`, `countdown`, `status`
   (`idle|countdown|typing|break|paused|completed|stopped`). All typing-style
   parameters are plain attributes set live by the sidebar sliders: `wpm`,
   `jitter` (per-key variance), `sentence_pause` (base pause after
   punctuation/newlines), `thinking_chance` (pause before a word),
   `typo_chance` (adjacent-QWERTY typo + backspace fix), and
   `rev_breaks`/`rev_interval` — periodic 2.5–7 s "revision breaks" at word
   boundaries so Google Docs version history segments like human writing.
3. **`DocsWriterApp`** — CustomTkinter window: sidebar with collapsible
   settings groups (`_section`, open/closed state persisted; Speed and Typing
   style open by default, Document history / Keyboard shortcuts / Language
   collapsed) holding 5 style sliders + revision-breaks switch, hotkey
   buttons (click records a new combo via a one-off pynput listener) and a
   segmented language picker cs/en/de; a "How it works" button (opens a
   `CTkToplevel` with localized usage docs incl. required macOS permissions)
   and a check-for-updates button (queries the GitHub releases API
   off-thread, compares tags against `APP_VERSION`, turns into a download
   button when newer). The main area is a sheet of paper with ONE textbox
   (`self._src`): while typing, the text gets the `pending` tag (pencil grey)
   and `_poll` strips it up to `engine.pos` (Tk `+Nc` counts Unicode code
   points, but `Text.count` counts non-BMP chars twice — use `len()` of
   `get()` for offsets); a 2 px blue caret frame (`_place_caret`,
   `bordermode="outside"` because Text counts padx into its border) follows
   the last typed glyph and blinks only while paused or on a break. The last run's result (`_last_result`, pending
   offset, progress) survives a language rebuild and is cleared by the first
   edit (`_reset_run_view`). Countdown is a card placed on the paper; the
   yellow permissions note shows only while permissions are missing; on an
   empty sheet "Paste text" is the filled primary action.
   Global hotkeys via `pynput.keyboard.GlobalHotKeys` (restarted by
   `_start_hotkeys()` whenever a binding changes): defaults ESC = stop,
   ⌃⇧V = start/pause — both work when another app is focused. `_on_start`
   checks `AXIsProcessTrusted` and shows a warning instead of silently
   typing nothing when the Accessibility permission is missing.

**Threading rule:** the engine thread never touches widgets and calls no UI
callbacks. The UI polls engine state every `POLL_MS` (50 ms) in
`DocsWriterApp._poll()` — the only place widgets are updated during a session.
Hotkey callbacks arrive on the listener thread and must enqueue callbacks
in `self._ui_queue`; only the main thread calls Tk, including `after`.
The main thread drains the queue every 100 ms. Permissions are checked every
2 seconds without prompting; global listeners start only when permitted.
Progress widgets redraw only when position, total or WPM change.

## Release 3.2.1

The WPM slider supports 5–480 in 1 WPM steps (475 intervals), rounded to
whole WPM. Default speed remains 180 WPM.
The main NSWindow uses full-size content with a transparent title bar and
hidden native title, preserving traffic-light controls. Apply AppKit window
styling only after Tk exists, via `NSOperationQueue.mainQueue()` so a nested
Tk resize callback retains its Tcl/Python thread state. Header drag handlers
move the window through Tk geometry;
the sidebar header reserves 40 px above its contents for native controls.

`launcher.py` is the py2app entry point and logs startup exceptions to
`~/Library/Logs/Docs Writer/startup.log`. `APP_VERSION` in `docs_writer.py`
is the single version source read by `setup.py` without importing the GUI.
`scripts/build_release.py` builds arm64 into a fresh `dist/release-*` directory,
collects dependency license texts and matching pynput source, signs ad-hoc,
and produces `DocsWriter.zip` and `SHA256SUMS.txt`. It does not notarize.
See `DISTRIBUTION.md` for Developer ID and licensing requirements.
Pinned build dependencies are in `requirements-build.txt`.

Run `python -m unittest discover -s tests -v`; opt into real window tests with
`DOCS_WRITER_GUI_TEST=1`. Run the packaged executable with `--smoke-test`:
it must open the window, print `STARTUP_OK version=3.2.1`, close and exit 0.
Never send keyboard events into the user's applications during automated tests.

## Dependencies

`customtkinter`, `pynput`, `pyobjc-framework-Quartz`, `py2app` (build only) —
all listed in `requirements.txt`.

## Keeping docs in sync

When changing behavior (delays, settings, hotkeys), update `README.md` (Czech,
user-facing) and this file to match.

## Conventions

- Code comments are in **Czech**. UI strings are localized: never hardcode
  them in widgets — add a key to all three languages in `STRINGS` (cs is
  the source of truth) and use `tr("key")`.
- Keep everything in the single `docs_writer.py` file unless it grows
  significantly; match the existing section-header comment style
  (`# ── Název ──…`).
