# CLAUDE.md

Guidance for Claude Code when working in this repository.

## What this project is

**Docs Writer** — a macOS desktop app that "types" pasted text into any other
application (Word, Google Docs, browser…) character by character, simulating a
human typist: variable per-key delays, longer pauses after punctuation and
newlines, and occasional random "thinking" pauses mid-text.

Typical flow: paste text → Start → 4-second countdown to click into the target
document → the app types there via synthetic keyboard events, a small floating
panel shows progress with Pause/Stop → ESC or Stop aborts, Continue resumes from
the exact character.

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
- Requires one permission: Accessibility (System Settings → Privacy & Security →
  Accessibility → allow Terminal, or the built `.app`). Without it the window
  opens but no keys are sent. Input Monitoring is NOT needed; never add an API
  that would prompt for it.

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
`PAYMENTS.md`. Voluntary contributions are separate: `DONATE_URL` (empty =
nothing is offered or counted), asked at most twice (`DONATE_AFTER`), never
while typing and never blocking anything.

The landing-page website lives in a separate repo:
[Lukynss/docs-writer-web](https://github.com/Lukynss/docs-writer-web)
(local folder `../docs-writer-web` — `index.html` + `SETUP.md`). Its
download/buy buttons are driven by the `CONFIG` object at the bottom of
`index.html` and point at this repo's GitHub releases. `GITHUB_REPO` at the
top of `docs_writer.py` powers the in-app update check.

## Architecture of docs_writer.py

Single file, top to bottom:

1. **Theme, settings, i18n.** Palette derived from the original logo
   (`LOGO_BLUE` #4F6FFF → `LOGO_DEEP` #2A3D99): dark logo-blue `DESK`/`SPINE`,
   logo blue as the only accent, a cool-white `PAPER` sheet with a folded
   corner, `INK` for typed text, `PENCIL` for pending text, last `FRESH_CHARS`
   characters blue. Settings live in `~/Library/Application Support/Docs
   Writer/settings.json`, are range-checked on load (`_number`, `STYLE_LIMITS`)
   and written atomically. Localization: `STRINGS` cs/en/de, ALL UI strings go
   through `tr()`; switching language calls `_rebuild_ui()`.
2. **Shortcuts.** `GlobalHotkeys` uses Carbon `RegisterEventHotKey` through
   ctypes: no permission, no listener thread. ESC is registered only while a run
   is active, so it works normally elsewhere. A combination held by another app
   fails to register and the UI says so.
3. **macOS helpers.** `_on_main` (run AppKit work on the main queue),
   `_accessibility_ok`, `_reset_own_permission` (clears the stale TCC entry of an
   older build, bundled app only), `_front_app`, `_activate_app` (falls back to
   `AXFrontmost`, macOS refuses plain activation from the background),
   `_keep_awake` (no App Nap or display sleep while typing).
   `_front_app` returns whoever really holds the keyboard: Spotlight-like panels
   take it while macOS still reports the document in front, so it also asks
   Accessibility (`_keyboard_pid`, 0.1 s timeout, never for our own process).
   `SwitchWatch` is a listen-only event tap for mouse buttons (and ⌘ ⌥ ⌃ when
   Input Monitoring happens to be granted). Measured on macOS 27: keys move to the new
   app the moment the button or key is *released*, the front app is reported 3 to
   100 ms later. So nothing is typed while it is held and for `SWITCH_HOLD`
   after. Keys sent just after the press still reach the document; do not
   retype them. `tests/support.py` simulates exactly this.
4. **Key sender.** `type_char` posts Quartz events with fixed (zero) modifier
   flags; `\n`/`\t` use hardware keycodes, everything else
   `CGEventKeyboardSetUnicodeString`. Text is normalized by `prepare_text` and
   split by `split_graphemes`, so emoji clusters go out as one key.
5. **`TypingEngine`.** Runs on a background thread; the UI polls `pos`, `total`,
   `countdown`, `status` (`idle|countdown|waiting|typing|break|paused|completed|
   stopped|error`), `target_name`. `_gate()` lets a key through only when the
   target app is in front; `_sleep()` is deadline-based, so set WPM = real WPM,
   and notices pause, stop and a lost target at once. `start(text, pos)` resumes.
   A typo is always fixed before stopping (`_stray`). `estimate()` uses the same
   model as `_delay()`; change both together.
6. **`RunPanel`.** Native non-activating `NSPanel` above the document: clicks on
   its Pause/Stop do not steal focus from the target app.
7. **`DocsWriterApp`.** CustomTkinter window: sidebar with collapsible style
   sections, the sheet with ONE textbox, onboarding guide on the empty sheet,
   native menu bar, Settings (⌘,) and How it works windows. `_advance_ink` moves
   a Tk mark instead of retagging the whole text (Tk `+Nc` counts code points).
   `_poll` runs every `POLL_MS`, slower (`HIDDEN_POLL_MS`) while the window is
   covered.

**Threading rule:** the engine thread never touches widgets and calls no UI
callbacks. Other threads put callables into `self._ui_queue`; only the main
thread calls Tk, including `after`. AppKit window styling goes through
`NSOperationQueue.mainQueue()` and only after Tk exists (an early
`NSApplication` breaks Tk). PyObjC resolves names lazily and not thread-safely:
Quartz names used by background threads are preloaded at import.

**Memory cleanup rule:** automatic garbage collection is off (`gc.disable()` in
`DocsWriterApp.__init__`), `_collect_garbage` runs it from a Tk timer every
`CLEANUP_MS`. Tk fonts and variables call Tcl in `__del__`; collected inside a
macOS callback (`_on_main` block, shortcut, panel button, `NSTimer`) they lose
Python's thread state and the process dies with `PyEval_RestoreThread … GIL is
released`. For the same reason never call Tk from such a callback, use `_ui_queue`.

**Pitfalls learned the hard way:** `NSWorkspace.frontmostApplication` only
updates while the main run loop runs. `CGEventSourceSecondsSinceLastEventType`
is refreshed up to 0.5 s late, do not use it for timing. A Tk canvas/label
redraw per typed key is the main CPU cost, so redraw only on change.

## Release

`APP_VERSION` in `docs_writer.py` is the single version source, read by
`setup.py` without importing the GUI. `launcher.py` is the py2app entry point and
logs to `~/Library/Logs/Docs Writer/startup.log`. `scripts/build_release.py`
builds arm64 into a fresh `dist/release-*` directory, copies licenses of the
libraries that are really bundled, strips local paths, signs and produces
`DocsWriter.zip` and `SHA256SUMS.txt`. Without options the signature is ad-hoc.
`--notarize` signs every binary with Developer ID and Hardened Runtime, sends the
app to Apple and staples the ticket; releases must use it. No entitlements: the
hardened build was measured to run without any. Setup is in `DISTRIBUTION.md`. Pinned build dependencies are in `requirements-build.txt`.
The website describes the current release: publish the release first, then the
web (`CONFIG.version` in `index.html`).

## Tests

```bash
.venv/bin/python -m unittest discover -s tests
DOCS_WRITER_GUI_TEST=1 .venv/bin/python -m unittest discover -s tests
```

`tests/support.py` has a virtual clock and a simulated desktop, so engine tests
run hours of typing in milliseconds; `tests/test_app.py` covers engine, text,
settings and shortcuts; `tests/test_window.py` opens real windows (opt-in) and
must never activate the app. Run the packaged executable with `--smoke-test`: it
opens the window, prints `STARTUP_OK version=…`, closes and exits 0.
Never send keyboard events into the user's applications during automated tests.

## Dependencies

`customtkinter`, `packaging`, PyObjC (`ApplicationServices`, `Cocoa`, `Quartz`)
and `py2app` (build only), all listed in `requirements.txt`. No pynput: it needed
Input Monitoring and brought LGPL obligations.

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
